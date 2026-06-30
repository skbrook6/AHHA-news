from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from models import Event
from utils import stable_hash

logger = logging.getLogger(__name__)

CN_TZ = timezone(timedelta(hours=8))


def _clean_html(text: Any) -> str:
    if text is None:
        return ""
    return BeautifulSoup(str(text), "lxml").get_text(" ", strip=True)


def _format_date_range(days: int) -> str:
    today = datetime.now(CN_TZ).date()
    start = today - timedelta(days=max(days - 1, 0))
    return f"{start.isoformat()}~{today.isoformat()}"


def _parse_cninfo_time(value: Any) -> str:
    """CNINFO usually returns annTime as Unix milliseconds."""
    if value in (None, ""):
        return ""
    try:
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value.strip())
        if isinstance(value, (int, float)):
            # annTime is usually epoch milliseconds.
            seconds = value / 1000 if value > 10_000_000_000 else value
            return datetime.fromtimestamp(seconds, tz=timezone.utc).astimezone(CN_TZ).isoformat()
    except Exception:
        pass
    text = str(value).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=CN_TZ).isoformat()
        except Exception:
            continue
    return text


def _normalize_adjunct_url(raw_url: str, base: str = "https://static.cninfo.com.cn/") -> str:
    raw_url = (raw_url or "").strip()
    if not raw_url:
        return ""
    if raw_url.startswith("http://") or raw_url.startswith("https://"):
        return raw_url
    return urljoin(base, raw_url.lstrip("/"))


def _clean_title(title: str) -> str:
    title = _clean_html(title)
    title = re.sub(r"\s+", " ", title).strip()
    return title


def pull_cninfo_announcements_source(source_cfg: dict[str, Any], max_events: int = 30) -> list[Event]:
    """Pull listed-company announcements from CNINFO.

    CNINFO is linked from the official CNINFO home page and covers 深市/沪市/北交所公告.
    This source is useful as a JSON-style fallback when individual exchange pages are JS rendered.
    """
    api_url = source_cfg.get("url") or "https://www.cninfo.com.cn/new/hisAnnouncement/query"
    request_cfg = source_cfg.get("request", {})
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Origin": "https://www.cninfo.com.cn",
        "Referer": "https://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search",
        "X-Requested-With": "XMLHttpRequest",
    }
    headers.update(request_cfg.get("headers", {}))
    timeout = request_cfg.get("timeout_seconds", 15)

    q = source_cfg.get("query", {})
    date_range = q.get("seDate") or _format_date_range(int(q.get("se_date_days", 3)))
    page_size = min(int(q.get("pageSize", max_events)), max_events)
    data = {
        "pageNum": str(q.get("pageNum", 1)),
        "pageSize": str(page_size),
        "column": q.get("column", "szse"),
        "tabName": q.get("tabName", "fulltext"),
        "plate": q.get("plate", ""),
        "stock": q.get("stock", ""),
        "searchkey": q.get("searchkey", ""),
        "secid": q.get("secid", ""),
        "category": q.get("category", ""),
        "trade": q.get("trade", ""),
        "seDate": date_range,
        "sortName": q.get("sortName", ""),
        "sortType": q.get("sortType", ""),
        "isHLtitle": str(q.get("isHLtitle", "true")).lower(),
    }

    logger.info("Pulling CNINFO announcements: %s | column=%s seDate=%s", source_cfg.get("id"), data["column"], data["seDate"])
    resp = requests.post(api_url, data=data, headers=headers, timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    records = payload.get("announcements") or payload.get("data") or []
    if isinstance(records, dict):
        records = records.get("list", []) or records.get("announcements", []) or []

    events: list[Event] = []
    for item in records[:max_events]:
        sec_code = str(item.get("secCode") or item.get("code") or "").strip()
        sec_name = _clean_title(item.get("secName") or item.get("stockName") or "")
        ann_title = _clean_title(item.get("announcementTitle") or item.get("title") or "")
        title = f"{sec_code} {sec_name}：{ann_title}".strip(" ：")
        if not ann_title:
            continue
        published_at = _parse_cninfo_time(item.get("announcementTime") or item.get("annTime") or item.get("publishTime"))
        url = _normalize_adjunct_url(item.get("adjunctUrl") or item.get("url") or item.get("announcementUrl") or "")
        summary_parts = []
        if item.get("announcementTypeName"):
            summary_parts.append(f"公告类型：{_clean_title(item.get('announcementTypeName'))}")
        if item.get("orgId"):
            summary_parts.append(f"orgId：{item.get('orgId')}")
        if sec_code or sec_name:
            summary_parts.append(f"证券：{sec_code} {sec_name}".strip())
        summary = "；".join(summary_parts)

        event_id = stable_hash(source_cfg.get("id", ""), url, title, published_at, item.get("announcementId", ""))
        events.append(
            Event(
                event_id=event_id,
                source_id=source_cfg.get("id", ""),
                source_name=source_cfg.get("name", ""),
                title=title,
                url=url,
                summary=summary,
                published_at=published_at,
                event_type=source_cfg.get("default_event_type", "company_action"),
                country=source_cfg.get("country", "CN"),
                language=source_cfg.get("language", "zh-CN"),
                raw={
                    "provider": "cninfo",
                    "query": data,
                    "announcement_id": item.get("announcementId", ""),
                    "sec_code": sec_code,
                    "sec_name": sec_name,
                    "adjunct_url": item.get("adjunctUrl", ""),
                },
            )
        )
    return events
