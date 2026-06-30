from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from models import Event
from utils import stable_hash

logger = logging.getLogger(__name__)
CN_TZ = timezone(timedelta(hours=8))


def _clean(value: Any) -> str:
    if value is None:
        return ""
    return BeautifulSoup(str(value), "lxml").get_text(" ", strip=True)


def _get_path(obj: Any, path: str | None, default: Any = None) -> Any:
    if not path:
        return default
    cur = obj
    for part in path.split("."):
        if cur is None:
            return default
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except Exception:
                return default
        elif isinstance(cur, dict):
            cur = cur.get(part, default)
        else:
            return default
    return cur


def _render_template(template: str, item: dict[str, Any]) -> str:
    class SafeDict(dict):
        def __missing__(self, key: str) -> str:
            return ""
    flat = SafeDict({k: _clean(v) for k, v in item.items()})
    try:
        return template.format_map(flat)
    except Exception:
        return template


def _parse_time(value: Any) -> str:
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10_000_000_000 else value
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc).astimezone(CN_TZ).isoformat()
        except Exception:
            return str(value)
    text = _clean(value)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d", "%Y年%m月%d日"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=CN_TZ).isoformat()
        except Exception:
            continue
    return text


def pull_json_api_source(source_cfg: dict[str, Any], max_events: int = 30) -> list[Event]:
    url = source_cfg["url"]
    request_cfg = source_cfg.get("request", {})
    timeout = request_cfg.get("timeout_seconds", 15)
    headers = request_cfg.get("headers", {})
    method = str(request_cfg.get("method", "GET")).upper()
    params = request_cfg.get("params", {}) or None
    json_body = request_cfg.get("json", None)
    form_body = request_cfg.get("data", None)

    logger.info("Pulling JSON API source: %s | %s", source_cfg.get("id"), url)
    if method == "POST":
        resp = requests.post(url, params=params, json=json_body, data=form_body, headers=headers, timeout=timeout)
    else:
        resp = requests.get(url, params=params, headers=headers, timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()

    parsing = source_cfg.get("json_parsing", {})
    records_path = parsing.get("records_path", "data")
    records = _get_path(payload, records_path, [])
    if isinstance(records, dict):
        for key in ("list", "records", "data", "items", "results"):
            if isinstance(records.get(key), list):
                records = records[key]
                break
    if not isinstance(records, list):
        records = []

    field_map = parsing.get("field_map", {})
    url_base = parsing.get("url_base", "")
    url_template = parsing.get("url_template", "")
    title_template = parsing.get("title_template", "")

    events: list[Event] = []
    for item in records[:max_events]:
        if not isinstance(item, dict):
            continue
        title = _render_template(title_template, item) if title_template else _clean(_get_path(item, field_map.get("title"), ""))
        if not title:
            continue
        raw_url = _render_template(url_template, item) if url_template else _clean(_get_path(item, field_map.get("url"), ""))
        event_url = urljoin(url_base or url, raw_url) if raw_url else ""
        published_at = _parse_time(_get_path(item, field_map.get("published_at"), ""))
        summary = _clean(_get_path(item, field_map.get("summary"), ""))
        content = _clean(_get_path(item, field_map.get("content"), ""))
        author = _clean(_get_path(item, field_map.get("author"), ""))
        event_id = stable_hash(source_cfg.get("id", ""), event_url, title, published_at)
        events.append(
            Event(
                event_id=event_id,
                source_id=source_cfg.get("id", ""),
                source_name=source_cfg.get("name", ""),
                title=title,
                url=event_url,
                summary=summary,
                content=content,
                author=author,
                published_at=published_at,
                event_type=source_cfg.get("default_event_type", "news"),
                country=source_cfg.get("country", ""),
                language=source_cfg.get("language", ""),
                raw={"provider": "json_api", "item": item},
            )
        )
    return events
