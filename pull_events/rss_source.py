from __future__ import annotations

import logging
from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Any

import feedparser
from bs4 import BeautifulSoup

from models import Event
from pull_events.article_date import fetch_article_published_at
from pull_events.http_utils import build_session, request_headers, request_timeout, request_verify
from utils import stable_hash

logger = logging.getLogger(__name__)

DEFAULT_RSS_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml, */*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def _clean_html(text: str | None) -> str:
    if not text:
        return ""
    return BeautifulSoup(text, "lxml").get_text(" ", strip=True)


def _parse_time(entry: Any) -> str:
    # RSS 常见字段：published, updated, pubDate
    for key in ("published", "updated", "created"):
        value = getattr(entry, key, None) or entry.get(key)
        if value:
            try:
                dt = parsedate_to_datetime(value)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.isoformat()
            except Exception:
                return str(value)
    return ""


def pull_rss_source(source_cfg: dict[str, Any], max_events: int = 30) -> list[Event]:
    url = source_cfg["url"]
    parsing_cfg = source_cfg.get("parsing", {}) or {}
    fetch_article_date = bool(parsing_cfg.get("fetch_article_date", False))

    headers = request_headers(source_cfg, DEFAULT_RSS_HEADERS)
    timeout = request_timeout(source_cfg, 15)
    verify = request_verify(source_cfg)
    session = build_session(source_cfg)

    logger.info("Pulling RSS source: %s | %s", source_cfg.get("id"), url)
    resp = session.get(url, headers=headers, timeout=timeout, verify=verify)
    resp.raise_for_status()

    feed = feedparser.parse(resp.content)
    if getattr(feed, "bozo", False):
        logger.warning("RSS parsed with warning: %s", getattr(feed, "bozo_exception", "unknown"))

    events: list[Event] = []
    for entry in feed.entries[:max_events]:
        title = _clean_html(entry.get("title", ""))
        link = entry.get("link", "")
        summary = _clean_html(entry.get("summary", "") or entry.get("description", ""))
        published_at = _parse_time(entry)
        article_date_error = ""
        if not published_at and fetch_article_date and link:
            try:
                published_at = fetch_article_published_at(link, source_cfg)
            except Exception as exc:
                article_date_error = repr(exc)
                logger.debug("article date fallback failed source=%s url=%s error=%s", source_cfg.get("id"), link, exc)

        event_id = stable_hash(source_cfg.get("id", ""), link, title, published_at)
        events.append(
            Event(
                event_id=event_id,
                source_id=source_cfg.get("id", ""),
                source_name=source_cfg.get("name", ""),
                title=title,
                url=link,
                summary=summary,
                published_at=published_at,
                event_type=source_cfg.get("default_event_type", "news"),
                country=source_cfg.get("country", ""),
                language=source_cfg.get("language", ""),
                raw={
                    "rss_id": entry.get("id", ""),
                    "tags": [t.get("term", "") for t in entry.get("tags", [])] if entry.get("tags") else [],
                    "article_date_fallback": fetch_article_date,
                    "article_date_error": article_date_error,
                },
            )
        )
    return events
