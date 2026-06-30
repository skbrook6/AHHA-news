from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import yaml

from models import Event

logger = logging.getLogger(__name__)


def load_importance_boost_config(path: str | Path | None) -> dict[str, Any]:
    """Load user-controlled temporary topic boosts.

    The file is intentionally independent from APIs.yaml so users can quickly
    change short-lived interests (e.g. World Cup, Gaokao, typhoon) without
    touching source configuration.
    """
    if not path:
        return {"enabled": False, "topics": []}
    p = Path(path)
    if not p.is_absolute():
        p = Path.cwd() / p
    if not p.exists():
        logger.info("Importance boost config not found: %s", p)
        return {"enabled": False, "topics": []}
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {"enabled": False, "topics": []}
    except Exception as exc:
        logger.warning("Failed to load importance boost config %s: %r", p, exc)
        return {"enabled": False, "topics": []}


def _norm_text(value: str) -> str:
    return (value or "").lower()


def _event_text(event: Event, fields: list[str] | None = None) -> str:
    fields = fields or ["title", "summary", "content"]
    parts: list[str] = []
    for field in fields:
        parts.append(str(getattr(event, field, "") or ""))
    return _norm_text("\n".join(parts))


def _match_keyword(text: str, keyword: str, *, regex: bool = False) -> bool:
    if not keyword:
        return False
    if regex:
        try:
            return re.search(keyword, text, flags=re.I) is not None
        except re.error:
            return False
    return _norm_text(keyword) in text


def _topic_matches(event: Event, topic: dict[str, Any]) -> tuple[bool, list[str]]:
    fields = topic.get("fields") or ["title", "summary", "content"]
    text = _event_text(event, list(fields))
    regex = bool(topic.get("regex", False))

    exclude_keywords = topic.get("exclude_keywords") or []
    for kw in exclude_keywords:
        if _match_keyword(text, str(kw), regex=regex):
            return False, []

    matched: list[str] = []
    for kw in topic.get("keywords") or []:
        if _match_keyword(text, str(kw), regex=regex):
            matched.append(str(kw))

    # require_all_keywords 用于更严格主题，例如同时要求“世界杯”和“赞助商”。
    if topic.get("require_all_keywords"):
        return len(matched) == len(topic.get("keywords") or []), matched
    return bool(matched), matched


def _append_reason(event: Event, reason: str) -> None:
    reason = (reason or "").strip()
    if not reason:
        return
    if event.classification_reason:
        if reason not in event.classification_reason:
            event.classification_reason = f"{event.classification_reason}; {reason}"
    else:
        event.classification_reason = reason


def _topic_record(topic: dict[str, Any], matched_keywords: list[str]) -> dict[str, Any]:
    return {
        "id": topic.get("id", ""),
        "name": topic.get("name", topic.get("id", "")),
        "matched_keywords": matched_keywords,
        "boost_score": int(topic.get("boost_score", 0) or 0),
        "min_score": topic.get("min_score"),
        "max_score": topic.get("max_score"),
        "preserve_after_llm": bool(topic.get("preserve_after_llm", True)),
        "reason": topic.get("reason", ""),
    }


def _apply_pre_llm(event: Event, topic: dict[str, Any], matched_keywords: list[str]) -> None:
    before = int(event.importance_score or 1)
    boost = int(topic.get("boost_score", 0) or 0)
    min_score = topic.get("min_score")
    max_score = topic.get("max_score")

    score = before + boost
    if min_score not in (None, ""):
        score = max(score, int(min_score))
    if max_score not in (None, ""):
        score = min(score, int(max_score))
    event.importance_score = max(1, min(10, int(score)))

    tags = [str(x).strip() for x in (topic.get("tags") or []) if str(x).strip()]
    event.event_tags = list(dict.fromkeys([*event.event_tags, *tags, str(topic.get("name") or topic.get("id") or "")]))[:30]
    event.frontend_tags = list(dict.fromkeys([*event.frontend_tags, *tags]))[:40]

    # 默认只在 other / unknown 时改事件类型，避免覆盖更明确的 monetary_policy / regulation 等。
    event_type_if_other = topic.get("event_type_if_other")
    if event_type_if_other and event.event_type in ("other", "unknown", "news", ""):
        event.event_type = str(event_type_if_other)

    force_event_type = topic.get("force_event_type")
    if force_event_type:
        if event.event_type and event.event_type != force_event_type:
            event.secondary_event_types = list(dict.fromkeys([event.event_type, *event.secondary_event_types]))[:8]
        event.event_type = str(force_event_type)

    reason = topic.get("reason") or f"命中用户关注主题：{topic.get('name', topic.get('id', ''))}"
    _append_reason(event, f"{reason}；关键词={','.join(matched_keywords[:5])}；importance {before}->{event.importance_score}")

    event.raw.setdefault("importance_boost", {})
    records = event.raw["importance_boost"].setdefault("matched_topics", [])
    records.append(_topic_record(topic, matched_keywords))


def _apply_post_llm(event: Event) -> None:
    boost_info = event.raw.get("importance_boost") or {}
    topics = boost_info.get("matched_topics") or []
    if not topics:
        return
    before = int(event.importance_score or 1)
    score = before
    preserved_names: list[str] = []
    for topic in topics:
        if not topic.get("preserve_after_llm", True):
            continue
        min_score = topic.get("min_score")
        max_score = topic.get("max_score")
        if min_score not in (None, ""):
            score = max(score, int(min_score))
        if max_score not in (None, ""):
            score = min(score, int(max_score))
        if topic.get("name"):
            preserved_names.append(str(topic.get("name")))
    event.importance_score = max(1, min(10, int(score)))
    if event.importance_score != before:
        _append_reason(event, f"用户关注主题保底分生效：{','.join(preserved_names)}；importance {before}->{event.importance_score}")

    # LLM 有时会重写 tags，这里把用户关注主题标签补回去，方便 dashboard 按 tag 过滤。
    for topic in topics:
        name = str(topic.get("name") or "").strip()
        if name:
            event.event_tags = list(dict.fromkeys([*event.event_tags, name]))[:30]
            event.frontend_tags = list(dict.fromkeys([*event.frontend_tags, name]))[:40]


def apply_importance_boosts(
    events: list[Event],
    boost_cfg: dict[str, Any] | None,
    *,
    stage: str = "pre_llm",
) -> tuple[list[Event], dict[str, Any]]:
    """Apply configurable user interest boost.

    stage="pre_llm": match keywords and add boost/min score before filtering.
    stage="post_llm": preserve min score/tags for previously matched topics.
    """
    cfg = boost_cfg or {}
    if not bool(cfg.get("enabled", False)):
        return events, {"enabled": False, "matched_events": 0, "matched_topics": {}}

    stats = {"enabled": True, "stage": stage, "matched_events": 0, "matched_topics": {}}
    if stage == "post_llm":
        for event in events:
            before = event.importance_score
            _apply_post_llm(event)
            if event.importance_score != before:
                stats["matched_events"] += 1
        return events, stats

    topics = [t for t in (cfg.get("topics") or []) if bool(t.get("enabled", True))]
    for event in events:
        event_matched = False
        for topic in topics:
            matched, matched_keywords = _topic_matches(event, topic)
            if not matched:
                continue
            _apply_pre_llm(event, topic, matched_keywords)
            event_matched = True
            topic_id = str(topic.get("id") or topic.get("name") or "unknown")
            stats["matched_topics"][topic_id] = int(stats["matched_topics"].get(topic_id, 0)) + 1
        if event_matched:
            stats["matched_events"] += 1
    return events, stats


def render_interest_profile_for_prompt(boost_cfg: dict[str, Any] | None) -> str:
    cfg = boost_cfg or {}
    if not bool(cfg.get("enabled", False)):
        return "无。"
    lines: list[str] = []
    for topic in cfg.get("topics") or []:
        if not bool(topic.get("enabled", True)):
            continue
        name = topic.get("name") or topic.get("id") or "未命名主题"
        keywords = "、".join(str(x) for x in (topic.get("keywords") or [])[:12])
        boost = topic.get("boost_score", 0)
        min_score = topic.get("min_score", "")
        max_score = topic.get("max_score", "")
        desc = topic.get("llm_guidance") or topic.get("reason") or ""
        lines.append(
            f"- {name}: keywords=[{keywords}], boost_score={boost}, min_score={min_score}, max_score={max_score}. {desc}"
        )
    return "\n".join(lines) if lines else "无。"
