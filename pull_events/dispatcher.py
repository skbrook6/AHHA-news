from __future__ import annotations

from typing import Any

from models import Event
from pull_events.cninfo_announcements_source import pull_cninfo_announcements_source
from pull_events.json_api_source import pull_json_api_source
from pull_events.rss_source import pull_rss_source
from pull_events.webpage_list_source import pull_webpage_list_source


def pull_source(source_cfg: dict[str, Any], max_events: int = 30) -> list[Event]:
    source_type = source_cfg.get("source_type")
    if source_type == "rss":
        return pull_rss_source(source_cfg, max_events=max_events)
    if source_type == "webpage_list":
        return pull_webpage_list_source(source_cfg, max_events=max_events)
    if source_type == "json_api":
        return pull_json_api_source(source_cfg, max_events=max_events)
    if source_type == "cninfo_announcements":
        return pull_cninfo_announcements_source(source_cfg, max_events=max_events)
    raise ValueError(f"Unsupported source_type: {source_type}")
