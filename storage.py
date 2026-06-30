from __future__ import annotations

from pathlib import Path
from typing import Iterable

from models import Event
from utils import append_jsonl, ensure_dir, read_json, today_yyyymmdd, write_json


class LocalEventStore:
    """本地事件存储。

    按日期保存运行数据，方便回看某一天的抓取、过滤、推送情况：

    - raw_events_YYYYMMDD.jsonl: 每个 source 原始拉取结果
    - temp_events_YYYYMMDD.jsonl: fresh events，已通过 seen 去重，但未处理
    - merged_events_YYYYMMDD.jsonl: 处理/合并后的事件。目前合并层仍是标题相似度去重，后续可替换为真正 merge。
    - filtered_events_YYYYMMDD.jsonl: 被过滤的事件，并带 reason
    - send_queue_YYYYMMDD.jsonl: 最终准备推送/已经推送的事件
    - source_health_YYYYMMDD.jsonl: 每轮每个 source 的健康状态，适合发现停更 RSS
    - push_results_YYYYMMDD.jsonl: 每轮推送渠道执行结果
    - run_summary_YYYYMMDD.jsonl: 每轮总体统计
    - seen_events.json: 跨轮次去重，避免重复推送
    """

    def __init__(self, data_dir: str | Path = "data", run_date: str | None = None) -> None:
        self.data_dir = ensure_dir(data_dir)
        self.run_date = run_date or today_yyyymmdd()
        self.seen_path = self.data_dir / "seen_events.json"
        self.seen: set[str] = set(read_json(self.seen_path, default=[]))

    def _dated_path(self, prefix: str) -> Path:
        return self.data_dir / f"{prefix}_{self.run_date}.jsonl"

    def is_seen(self, event_id: str) -> bool:
        return event_id in self.seen

    def mark_seen(self, event_id: str) -> None:
        self.seen.add(event_id)

    def flush_seen(self) -> None:
        write_json(self.seen_path, sorted(self.seen))

    def save_raw_events(self, events: Iterable[Event]) -> None:
        path = self._dated_path("raw_events")
        for event in events:
            append_jsonl(path, event.to_dict())

    def save_temp_events(self, events: Iterable[Event]) -> None:
        path = self._dated_path("temp_events")
        for event in events:
            append_jsonl(path, event.to_dict())

    def save_merged_events(self, events: Iterable[Event]) -> None:
        path = self._dated_path("merged_events")
        for event in events:
            append_jsonl(path, event.to_dict())

    def save_send_queue(self, events: Iterable[Event]) -> None:
        path = self._dated_path("send_queue")
        for event in events:
            append_jsonl(path, event.to_dict())

    def save_filtered_events(self, events: Iterable[Event], reason: str) -> None:
        path = self._dated_path("filtered_events")
        for event in events:
            row = event.to_dict()
            row["filter_reason"] = reason
            append_jsonl(path, row)

    def save_source_health(self, row: dict) -> None:
        append_jsonl(self._dated_path("source_health"), row)

    def save_push_results(self, row: dict) -> None:
        append_jsonl(self._dated_path("push_results"), row)

    def save_run_summary(self, row: dict) -> None:
        append_jsonl(self._dated_path("run_summary"), row)
