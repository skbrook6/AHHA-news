from __future__ import annotations

import re
from datetime import timezone
from typing import Any

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

from pull_events.http_utils import build_session, request_headers, request_timeout, request_verify

DEFAULT_ARTICLE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

DATE_PATTERNS = [
    r"20\d{2}[-/.年]\d{1,2}[-/.月]\d{1,2}日?\s*\d{0,2}:?\d{0,2}:?\d{0,2}",
    r"20\d{2}[-/.年]\d{1,2}[-/.月]\d{1,2}日?",
    r"\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?",
]

META_KEYS = [
    "article:published_time", "pubdate", "publishdate", "publish_date", "date", "datetime",
    "weibo: article:create_at", "weibo:article:create_at", "created", "dc.date",
]


def _clean_date_text(value: str) -> str:
    value = (value or "").strip()
    value = value.replace("年", "-").replace("月", "-").replace("日", "")
    value = value.replace("/", "-").replace(".", "-")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _parse_date(value: str) -> str:
    value = _clean_date_text(value)
    if not value:
        return ""
    try:
        dt = date_parser.parse(value, fuzzy=True)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return ""


def extract_published_at_from_html(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")

    # 1) meta tags
    for tag in soup.find_all("meta"):
        key = (tag.get("property") or tag.get("name") or tag.get("itemprop") or "").strip().lower()
        if key in META_KEYS or any(k in key for k in ["publish", "pubdate", "date"]):
            content = tag.get("content") or tag.get("value") or ""
            parsed = _parse_date(content)
            if parsed:
                return parsed

    # 2) common visible date locations
    selectors = [
        ".date", ".time", ".source", ".info", ".article-info", ".pubtime", ".publish-time",
        "#pubtime", "#publishTime", "#source", "span", "p",
    ]
    for selector in selectors:
        for node in soup.select(selector)[:50]:
            text = node.get_text(" ", strip=True)
            for pattern in DATE_PATTERNS:
                m = re.search(pattern, text)
                if m:
                    parsed = _parse_date(m.group(0))
                    if parsed:
                        return parsed

    # 3) whole document fallback, limited to first chars
    text = soup.get_text(" ", strip=True)[:5000]
    for pattern in DATE_PATTERNS:
        m = re.search(pattern, text)
        if m:
            parsed = _parse_date(m.group(0))
            if parsed:
                return parsed
    return ""


def fetch_article_published_at(url: str, source_cfg: dict[str, Any]) -> str:
    if not url:
        return ""
    session = build_session(source_cfg)
    headers = request_headers(source_cfg, DEFAULT_ARTICLE_HEADERS)
    timeout = request_timeout(source_cfg, 12)
    verify = request_verify(source_cfg)
    resp = session.get(url, headers=headers, timeout=timeout, verify=verify)
    resp.raise_for_status()
    if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding
    return extract_published_at_from_html(resp.text)
