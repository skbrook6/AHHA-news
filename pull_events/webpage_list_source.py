from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag
from dateutil import parser as date_parser

from models import Event
from pull_events.article_date import fetch_article_published_at
from pull_events.http_utils import build_session, request_headers, request_timeout, request_verify
from utils import now_utc_iso, stable_hash

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

DATE_PATTERNS = [
    r"(?P<date>20\d{2}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)",
    r"(?P<date>\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)",
    r"(?P<date>\d{1,2}[-/.月]\d{1,2}日?)",
]

BAD_TITLE_KEYWORDS = {
    "首页", "上一页", "下一页", "尾页", "联系我们", "网站地图", "法律声明", "English", "微博", "微信",
    "无障碍", "移动端", "APP下载", "更多", "查询", "重置", "打印", "关闭窗口", "返回顶部",
}


def _clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text.strip(" \t\r\n\u3000|｜-")


def _normalize_chinese_date(text: str) -> str:
    text = _clean_text(text)
    text = text.replace("年", "-").replace("月", "-").replace("日", "")
    text = text.replace("/", "-").replace(".", "-")
    text = re.sub(r"\s+", " ", text)
    return text


def _extract_date_text(text: str, date_regex: str | None = None) -> str:
    text = _clean_text(text)
    patterns = [date_regex] if date_regex else DATE_PATTERNS
    for pattern in patterns:
        if not pattern:
            continue
        match = re.search(pattern, text)
        if match:
            if "date" in match.groupdict():
                return match.group("date")
            return match.group(0)
    return ""


def _parse_date(date_text: str, *, default_year: int | None = None) -> str:
    date_text = _normalize_chinese_date(date_text)
    if not date_text:
        return ""

    # MM-DD 这种公告页常见格式，补当前年份。
    if re.fullmatch(r"\d{1,2}-\d{1,2}", date_text):
        year = default_year or datetime.now().year
        date_text = f"{year}-{date_text}"

    try:
        dt = date_parser.parse(date_text, fuzzy=True)
    except Exception:
        return ""

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _looks_like_bad_title(title: str, min_title_length: int) -> bool:
    title = _clean_text(title)
    if len(title) < min_title_length:
        return True
    if title in BAD_TITLE_KEYWORDS:
        return True
    if re.fullmatch(r"\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?", title):
        return True
    if re.fullmatch(r"\d{1,2}[-/.月]\d{1,2}日?", title):
        return True
    return False


def _same_domain_or_allowed(url: str, allowed_domains: list[str]) -> bool:
    if not allowed_domains:
        return True
    host = urlparse(url).netloc.lower()
    return any(host == d.lower() or host.endswith("." + d.lower()) for d in allowed_domains)


def _candidate_items(soup: BeautifulSoup, cfg: dict[str, Any]) -> list[Tag]:
    item_selector = cfg.get("item_selector")
    if item_selector:
        return [x for x in soup.select(item_selector) if isinstance(x, Tag)]

    # 默认从 a 标签开始，再用父节点作为日期搜索范围。
    return [x for x in soup.find_all("a") if isinstance(x, Tag)]


def _get_anchor(item: Tag, cfg: dict[str, Any]) -> Tag | None:
    title_selector = cfg.get("title_selector")
    if title_selector:
        selected = item.select_one(title_selector)
        return selected if isinstance(selected, Tag) else None
    if item.name == "a":
        return item
    found = item.find("a")
    return found if isinstance(found, Tag) else None


def _item_scope_text(item: Tag, anchor: Tag, cfg: dict[str, Any]) -> str:
    # 优先用 anchor 本身 + 后续少量 sibling。很多官网列表结构是：<a>标题</a> 2026-05-29。
    sibling_parts = [anchor.get_text(" ", strip=True)]
    max_siblings = int(cfg.get("date_next_siblings", 4))
    for sibling in list(anchor.next_siblings)[:max_siblings]:
        if isinstance(sibling, Tag):
            if sibling.name == "a":
                break
            sibling_parts.append(sibling.get_text(" ", strip=True))
        else:
            sibling_parts.append(str(sibling))
    sibling_text = _clean_text(" ".join(sibling_parts))
    if _extract_date_text(sibling_text, date_regex=cfg.get("date_regex")):
        return sibling_text

    scope = item
    parent_depth = int(cfg.get("date_parent_depth", 1))
    for _ in range(max(0, parent_depth)):
        if scope.parent and isinstance(scope.parent, Tag):
            scope = scope.parent
    return _clean_text(scope.get_text(" ", strip=True) or sibling_text)


def _summary_from_item(item: Tag, anchor: Tag, cfg: dict[str, Any]) -> str:
    summary_selector = cfg.get("summary_selector")
    if summary_selector:
        selected = item.select_one(summary_selector)
        if selected:
            return _clean_text(selected.get_text(" ", strip=True))
    text = _clean_text(item.get_text(" ", strip=True))
    title = _clean_text(anchor.get_text(" ", strip=True))
    if title and text.startswith(title):
        text = _clean_text(text[len(title):])
    return text[:500]


def pull_webpage_list_source(source_cfg: dict[str, Any], max_events: int = 30) -> list[Event]:
    source_id = source_cfg.get("id", "unknown_source")
    source_name = source_cfg.get("name", source_id)
    url = source_cfg["url"]
    timeout = request_timeout(source_cfg, 15)
    encoding = source_cfg.get("encoding")
    parser = source_cfg.get("html_parser", "lxml")
    base_url = source_cfg.get("base_url") or url
    min_title_length = int(source_cfg.get("min_title_length", 6))
    require_date = bool(source_cfg.get("require_date", True))
    fetch_article_date = bool(source_cfg.get("fetch_article_date", False) or (source_cfg.get("parsing", {}) or {}).get("fetch_article_date", False))
    date_regex = source_cfg.get("date_regex")
    default_year = source_cfg.get("default_year")
    allowed_domains = source_cfg.get("allowed_domains") or []
    include_url_patterns = source_cfg.get("include_url_patterns") or []
    exclude_title_keywords = source_cfg.get("exclude_title_keywords") or []
    source_default_type = source_cfg.get("default_event_type", "unknown")

    headers = request_headers(source_cfg, DEFAULT_HEADERS)
    verify = request_verify(source_cfg)
    session = build_session(source_cfg)
    logger.info("Pulling webpage-list source: %s | %s", source_id, url)

    resp = session.get(url, headers=headers, timeout=timeout, verify=verify)
    resp.raise_for_status()
    if encoding:
        resp.encoding = encoding
    elif not resp.encoding or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding

    soup = BeautifulSoup(resp.text, parser)
    events: list[Event] = []
    seen_urls: set[str] = set()

    for item in _candidate_items(soup, source_cfg):
        anchor = _get_anchor(item, source_cfg)
        if not anchor:
            continue
        title = _clean_text(anchor.get("title") or anchor.get_text(" ", strip=True))
        if _looks_like_bad_title(title, min_title_length):
            continue
        if any(k in title for k in exclude_title_keywords):
            continue

        href = (anchor.get("href") or "").strip()
        if not href or href.startswith("javascript:") or href.startswith("#"):
            continue
        full_url = urljoin(base_url, href)
        if allowed_domains and not _same_domain_or_allowed(full_url, allowed_domains):
            continue
        if include_url_patterns and not any(re.search(p, full_url) for p in include_url_patterns):
            continue
        if full_url in seen_urls:
            continue

        scope_text = _item_scope_text(item, anchor, source_cfg)
        date_text = _extract_date_text(scope_text, date_regex=date_regex)
        published_at = _parse_date(date_text, default_year=default_year)
        article_date_error = ""
        if not published_at and fetch_article_date:
            try:
                published_at = fetch_article_published_at(full_url, source_cfg)
            except Exception as exc:
                article_date_error = repr(exc)
                logger.debug("article date fallback failed source=%s url=%s error=%s", source_id, full_url, exc)
        if require_date and not published_at:
            continue

        summary = _summary_from_item(item, anchor, source_cfg)
        event_id = stable_hash(source_id, full_url, title, published_at)
        events.append(
            Event(
                event_id=event_id,
                source_id=source_id,
                source_name=source_name,
                title=title,
                url=full_url,
                summary=summary,
                published_at=published_at,
                discovered_at=now_utc_iso(),
                event_type=source_default_type,
                country=source_cfg.get("country", "CN"),
                language=source_cfg.get("language", "zh-CN"),
                raw={
                    "source_type": "webpage_list",
                    "date_text": date_text,
                    "scope_text": scope_text[:1000],
                    "article_date_fallback": fetch_article_date,
                    "article_date_error": article_date_error,
                },
            )
        )
        seen_urls.add(full_url)
        if len(events) >= max_events:
            break

    return events
