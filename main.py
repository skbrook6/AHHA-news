from __future__ import annotations

import logging
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from models import Event
from process_events.classify import classify_events
from process_events.deduplicate import deduplicate_events
from process_events.filter import event_age_days, filter_events, parse_event_datetime
from process_events.stock_matcher import enrich_events_with_stocks
from process_events.llm_analyzer import analyze_events_with_llm
from process_events.importance_boost import apply_importance_boosts, load_importance_boost_config
from pull_events.dispatcher import pull_source
from push.dispatcher import push_events
from storage import LocalEventStore
from storage_db import EventDatabase
from utils import load_yaml, setup_logging, today_yyyymmdd

logger = logging.getLogger(__name__)


def _format_counter(counter: Counter[str]) -> str:
    if not counter:
        return "{}"
    return ", ".join(f"{key}={value}" for key, value in counter.most_common())


def _iso(dt: datetime | None) -> str:
    return dt.astimezone(timezone.utc).isoformat() if dt else ""


def _source_health_row(
    *,
    run_id: str,
    run_date: str,
    source: dict,
    pulled: list[Event],
    fresh_count: int,
    seen_skipped: int,
    max_event_age_days: int | None,
    now: datetime,
    error: str = "",
) -> dict:
    parsed_times: list[datetime] = []
    missing_time_count = 0
    too_old_count = 0

    for event in pulled:
        dt = parse_event_datetime(event.published_at)
        if dt is None:
            missing_time_count += 1
            continue
        dt = dt.astimezone(timezone.utc)
        parsed_times.append(dt)
        if max_event_age_days is not None:
            age = (now - dt).total_seconds() / 86400
            if age > max_event_age_days:
                too_old_count += 1

    newest = max(parsed_times) if parsed_times else None
    oldest = min(parsed_times) if parsed_times else None
    newest_age_days = (now - newest).total_seconds() / 86400 if newest else None
    oldest_age_days = (now - oldest).total_seconds() / 86400 if oldest else None

    # 对 source 级别做停更/质量提示。
    # 不是直接关闭 source，而是写入 source_health_YYYYMMDD.jsonl，人工查看后在 APIs.yaml 里 enabled:false。
    if error:
        status = "error"
    elif not pulled:
        status = "empty"
    elif not parsed_times:
        status = "no_valid_time"
    elif max_event_age_days is not None and newest_age_days is not None and newest_age_days > max_event_age_days:
        status = "stale"
    elif max_event_age_days is not None and pulled and too_old_count == len(pulled):
        status = "all_events_too_old"
    else:
        status = "ok"

    return {
        "run_id": run_id,
        "run_date": run_date,
        "checked_at_utc": now.isoformat(),
        "source_id": source.get("id", "unknown_source"),
        "source_name": source.get("name", ""),
        "enabled": bool(source.get("enabled", True)),
        "source_type": source.get("source_type", ""),
        "url": source.get("url", ""),
        "status": status,
        "error": error,
        "pulled": len(pulled),
        "fresh": fresh_count,
        "seen_skipped": seen_skipped,
        "missing_time_count": missing_time_count,
        "too_old_count": too_old_count,
        "newest_published_at": _iso(newest),
        "oldest_published_at": _iso(oldest),
        "newest_age_days": round(newest_age_days, 3) if newest_age_days is not None else None,
        "oldest_age_days": round(oldest_age_days, 3) if oldest_age_days is not None else None,
        "max_event_age_days": max_event_age_days,
        "sample_titles": [event.title for event in pulled[:5]],
    }


def run_once(config_path: str = "APIs.yaml") -> int:
    cfg = load_yaml(config_path)
    runtime_cfg = cfg.get("runtime", {})
    run_date = today_yyyymmdd()
    run_id = f"{run_date}-{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc)

    data_dir = runtime_cfg.get("data_dir", "data")
    stock_csv_path = runtime_cfg.get("stock_csv_path", "data/stocks.csv")
    db_path = runtime_cfg.get("db_path", "data/events.db")
    max_events = int(runtime_cfg.get("max_events_per_source_per_round", 30))
    debug_pipeline = bool(runtime_cfg.get("debug_pipeline", True))
    filter_cfg = runtime_cfg.get("filters", {})
    importance_boosts_path = runtime_cfg.get("importance_boosts_path", "configs/importance_boosts.yaml")
    importance_boost_cfg = load_importance_boost_config(importance_boosts_path)
    require_published_at = bool(filter_cfg.get("require_published_at", True))
    min_importance_score = int(filter_cfg.get("min_importance_score", 2))
    raw_max_event_age_days = filter_cfg.get("max_event_age_days", 3)
    max_event_age_days = None if raw_max_event_age_days in (None, "", "none", "None") else int(raw_max_event_age_days)

    logger.info("Date check: run_date=%s run_id=%s now_utc=%s", run_date, run_id, now.isoformat())

    store = LocalEventStore(data_dir=data_dir, run_date=run_date)
    new_events: list[Event] = []

    round_stats = {
        "enabled_sources": 0,
        "source_success": 0,
        "source_failed": 0,
        "pulled_total": 0,
        "fresh_total": 0,
        "seen_skipped_total": 0,
        "after_dedup": 0,
        "after_classify": 0,
        "importance_boost_matched_events": 0,
        "filtered_missing_time": 0,
        "filtered_too_old": 0,
        "filtered_low_importance": 0,
        "after_filter": 0,
        "pushed": 0,
    }

    logger.info("Round started. config=%s max_events_per_source=%s", config_path, max_events)

    for source in cfg.get("sources", []):
        source_id = source.get("id", "unknown_source")
        if not source.get("enabled", True):
            if debug_pipeline:
                logger.info("PIPELINE source=%s enabled=false skipped", source_id)
            continue

        round_stats["enabled_sources"] += 1
        try:
            pulled = pull_source(source, max_events=max_events)
            store.save_raw_events(pulled)

            fresh = [e for e in pulled if not store.is_seen(e.event_id)]
            seen_skipped = len(pulled) - len(fresh)

            for e in fresh:
                store.mark_seen(e.event_id)
            store.save_temp_events(fresh)
            new_events.extend(fresh)

            source_health = _source_health_row(
                run_id=run_id,
                run_date=run_date,
                source=source,
                pulled=pulled,
                fresh_count=len(fresh),
                seen_skipped=seen_skipped,
                max_event_age_days=max_event_age_days,
                now=now,
            )
            store.save_source_health(source_health)

            round_stats["source_success"] += 1
            round_stats["pulled_total"] += len(pulled)
            round_stats["fresh_total"] += len(fresh)
            round_stats["seen_skipped_total"] += seen_skipped

            logger.info(
                "PIPELINE source=%s status=%s pulled=%d fresh=%d seen_skipped=%d newest=%s newest_age_days=%s missing_time=%d too_old=%d",
                source_id,
                source_health["status"],
                len(pulled),
                len(fresh),
                seen_skipped,
                source_health["newest_published_at"] or "",
                source_health["newest_age_days"],
                source_health["missing_time_count"],
                source_health["too_old_count"],
            )
        except Exception as exc:
            round_stats["source_failed"] += 1
            store.save_source_health(
                _source_health_row(
                    run_id=run_id,
                    run_date=run_date,
                    source=source,
                    pulled=[],
                    fresh_count=0,
                    seen_skipped=0,
                    max_event_age_days=max_event_age_days,
                    now=now,
                    error=repr(exc),
                )
            )
            logger.exception("PIPELINE source=%s failed", source_id)

    store.flush_seen()

    before_dedup = len(new_events)
    processed = deduplicate_events(new_events)
    after_dedup = len(processed)
    dedup_skipped = before_dedup - after_dedup
    round_stats["after_dedup"] = after_dedup

    processed = classify_events(processed)
    processed = enrich_events_with_stocks(processed, stock_csv_path=stock_csv_path)

    # v10.4: 用户阶段性关注主题加分。必须在第一次 filter 前执行，
    # 这样世界杯/高考等低规则分新闻可以先“出线”，再交给 LLM 语义校验。
    processed, pre_boost_stats = apply_importance_boosts(processed, importance_boost_cfg, stage="pre_llm")
    round_stats["importance_boost_matched_events"] = int(pre_boost_stats.get("matched_events", 0))
    if pre_boost_stats.get("enabled"):
        logger.info("PIPELINE importance_boost pre_llm matched_events=%s matched_topics=%s", pre_boost_stats.get("matched_events"), pre_boost_stats.get("matched_topics"))

    round_stats["after_classify"] = len(processed)

    # v10.1 pipeline:
    # 1) 先用规则层做基础清洗，避免没有时间、过旧、明显低分的新闻浪费 LLM 调用；
    # 2) 对“即将进入推送候选集”的新闻强制跑 LLM 校验；
    # 3) LLM 可能修正 event_type / individual_stock / importance / 资产影响；
    # 4) 再按 LLM 后的最终分数过滤一次，然后入库和推送。
    pre_filter_result = filter_events(
        processed,
        require_published_at=require_published_at,
        min_importance_score=min_importance_score,
        max_event_age_days=max_event_age_days,
        now=now,
    )
    round_stats["filtered_missing_time"] = len(pre_filter_result.missing_time)
    round_stats["filtered_too_old"] = len(pre_filter_result.too_old)
    round_stats["filtered_low_importance"] = len(pre_filter_result.low_importance)
    store.save_filtered_events(pre_filter_result.missing_time, reason="missing_published_at")
    store.save_filtered_events(pre_filter_result.too_old, reason=f"older_than_{max_event_age_days}_days")
    store.save_filtered_events(pre_filter_result.low_importance, reason=f"rule_importance_lt_{min_importance_score}")

    processed = pre_filter_result.kept
    llm_cfg = dict(runtime_cfg.get("llm", {}) or {})
    llm_cfg.setdefault("importance_boosts_path", importance_boosts_path)
    llm_enabled = bool(llm_cfg.get("enabled", False))
    processed = analyze_events_with_llm(processed, llm_cfg, force_all=llm_enabled)

    # v10.4: LLM 可能会重写 importance/tags。对命中用户关注主题的新闻，
    # 在 LLM 后再执行一次“保底分/标签补回”，避免被最终过滤误删。
    processed, post_boost_stats = apply_importance_boosts(processed, importance_boost_cfg, stage="post_llm")

    # 如果开启 require_ok_for_push，则 LLM 调用失败/跳过的事件不会进入推送，
    # 避免“未经 LLM 校验”的新闻被 ntfy / 邮件发出去。
    if llm_enabled and bool(llm_cfg.get("require_ok_for_push", True)):
        llm_ready = [e for e in processed if e.llm_status == "ok"]
        llm_not_ready = [e for e in processed if e.llm_status != "ok"]
        if llm_not_ready:
            store.save_filtered_events(llm_not_ready, reason="llm_not_ok_for_push")
            logger.info("PIPELINE llm_not_ok_for_push=%d", len(llm_not_ready))
        processed = llm_ready

    # 当前 merged_events 文件保存的是“规则分类 + LLM 校验后的候选事件”。
    store.save_merged_events(processed)

    final_filter_result = filter_events(
        processed,
        require_published_at=require_published_at,
        min_importance_score=min_importance_score,
        max_event_age_days=max_event_age_days,
        now=now,
    )
    if final_filter_result.low_importance:
        store.save_filtered_events(final_filter_result.low_importance, reason=f"llm_importance_lt_{min_importance_score}")
        round_stats["filtered_low_importance"] += len(final_filter_result.low_importance)
    processed = final_filter_result.kept
    round_stats["after_filter"] = len(processed)

    type_counter = Counter(e.event_type for e in processed)
    importance_counter = Counter(str(e.importance_score) for e in processed)
    source_counter = Counter(e.source_id for e in processed)

    store.save_send_queue(processed)
    database = EventDatabase(db_path)
    try:
        database.upsert_events(processed)
    finally:
        database.close()
    push_results = push_events(processed, cfg.get("push", {}))
    store.save_push_results({
        "run_id": run_id,
        "run_date": run_date,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "event_count": len(processed),
        "results": push_results,
    })
    pushed_ok_channels = sum(1 for result in push_results if result.get("ok"))
    pushed_failed_channels = sum(1 for result in push_results if not result.get("ok"))
    round_stats["pushed"] = len(processed)
    round_stats["push_ok_channels"] = pushed_ok_channels
    round_stats["push_failed_channels"] = pushed_failed_channels

    run_summary = {
        "run_id": run_id,
        "run_date": run_date,
        "started_at_utc": now.isoformat(),
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "config_path": config_path,
        "max_events_per_source": max_events,
        "db_path": db_path,
        "stock_csv_path": stock_csv_path,
        "filters": {
            "require_published_at": require_published_at,
            "min_importance_score": min_importance_score,
            "max_event_age_days": max_event_age_days,
        },
        "importance_boosts": {
            "path": importance_boosts_path,
            "enabled": bool(importance_boost_cfg.get("enabled", False)),
            "pre_llm": pre_boost_stats if "pre_boost_stats" in locals() else {},
            "post_llm": post_boost_stats if "post_boost_stats" in locals() else {},
        },
        "llm": {
            "enabled": bool(runtime_cfg.get("llm", {}).get("enabled", False)),
            "provider": runtime_cfg.get("llm", {}).get("provider", ""),
            "model": runtime_cfg.get("llm", {}).get("model", ""),
        },
        "stats": {**round_stats, "dedup_skipped": dedup_skipped},
        "push_results": push_results,
        "type_distribution": dict(type_counter),
        "importance_distribution": dict(importance_counter),
        "source_distribution": dict(source_counter),
    }
    store.save_run_summary(run_summary)

    logger.info(
        "PIPELINE round_summary run_id=%s enabled_sources=%d success=%d failed=%d pulled=%d fresh=%d seen_skipped=%d dedup_skipped=%d after_dedup=%d after_classify=%d filtered_missing_time=%d filtered_too_old=%d filtered_low_importance=%d importance_boost_matched=%d after_filter=%d pushed=%d push_ok_channels=%d push_failed_channels=%d",
        run_id,
        round_stats["enabled_sources"],
        round_stats["source_success"],
        round_stats["source_failed"],
        round_stats["pulled_total"],
        round_stats["fresh_total"],
        round_stats["seen_skipped_total"],
        dedup_skipped,
        round_stats["after_dedup"],
        round_stats["after_classify"],
        round_stats["filtered_missing_time"],
        round_stats["filtered_too_old"],
        round_stats["filtered_low_importance"],
        round_stats["importance_boost_matched_events"],
        round_stats["after_filter"],
        round_stats["pushed"],
        round_stats.get("push_ok_channels", 0),
        round_stats.get("push_failed_channels", 0),
    )
    logger.info("PIPELINE type_distribution %s", _format_counter(type_counter))
    logger.info("PIPELINE importance_distribution %s", _format_counter(importance_counter))
    logger.info("PIPELINE source_distribution %s", _format_counter(source_counter))

    return len(processed)


def main() -> None:
    config_path = Path("APIs.yaml")
    cfg = load_yaml(config_path)
    runtime_cfg = cfg.get("runtime", {})
    setup_logging(runtime_cfg.get("log_dir", "logs"))

    sleep_seconds = int(runtime_cfg.get("sleep_seconds", 60))
    logger.info("China News Pusher started. sleep_seconds=%s", sleep_seconds)

    while True:
        count = run_once(str(config_path))
        logger.info("Round completed. pushed_events=%d", count)
        time.sleep(sleep_seconds)


if __name__ == "__main__":
    main()
