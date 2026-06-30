from __future__ import annotations

import logging
import os
import time
from typing import Any
from urllib.parse import quote

import requests

from models import Event
from process_events.formatter import format_event_message, format_event_title

logger = logging.getLogger(__name__)


def _get_secret(value: str | None = None, env_name: str | None = None) -> str:
    if value:
        return str(value)
    if env_name:
        return os.getenv(env_name, "")
    return ""


def _truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def _channel_allows_event(event: Event, cfg: dict[str, Any]) -> bool:
    min_importance = int(cfg.get("min_importance_score", 0) or 0)
    if event.importance_score < min_importance:
        return False
    allowed_types = cfg.get("event_types") or []
    if allowed_types and event.event_type not in set(allowed_types):
        return False
    return True


def push_app(events: list[Event], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Send real-time app notifications.

    Supported providers:
    - ntfy: Android/iOS app, no API key required if using public ntfy.sh topic.
    - bark: iOS app, device key required.
    - pushplus: WeChat push service, token required.
    """
    provider = str(cfg.get("provider", "ntfy")).lower().strip()
    selected = [event for event in events if _channel_allows_event(event, cfg)]
    if not selected:
        return []

    if provider == "ntfy":
        return _push_ntfy(selected, cfg)
    if provider == "bark":
        return _push_bark(selected, cfg)
    if provider == "pushplus":
        return _push_pushplus(selected, cfg)
    raise ValueError(f"Unsupported app push provider: {provider}")


def _push_ntfy(events: list[Event], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    server_url = str(cfg.get("server_url", "https://ntfy.sh")).rstrip("/")
    topic = _get_secret(cfg.get("topic"), cfg.get("topic_env"))
    if not topic:
        raise ValueError("ntfy app push requires 'topic' or 'topic_env'")

    priority = str(cfg.get("priority", "default"))
    tags = cfg.get("tags", ["newspaper"])
    tags_header = ",".join(tags) if isinstance(tags, list) else str(tags)
    timeout = int(cfg.get("timeout_seconds", 15))
    delay = float(cfg.get("delay_seconds", 0.2))
    max_body_chars = int(cfg.get("max_body_chars", 1200))

    url = f"{server_url}/{quote(topic, safe='')}"
    results: list[dict[str, Any]] = []
    for event in events:
        title = _truncate(format_event_title(event), 140)
        body = _truncate(format_event_message(event, include_heading=False), max_body_chars)
        # IMPORTANT:
        # Python requests encodes HTTP header values as latin-1. Chinese titles in
        # ntfy headers such as "Title" will raise UnicodeEncodeError. ntfy also
        # accepts these options as URL query parameters, which are UTF-8 encoded
        # safely by requests. Keep HTTP headers ASCII-only.
        params = {
            "title": title,
            "priority": priority,
            "tags": tags_header,
        }
        if event.url:
            params["click"] = event.url
        headers = {
            "Content-Type": "text/plain; charset=utf-8",
        }
        try:
            resp = requests.post(
                url,
                params=params,
                data=body.encode("utf-8"),
                headers=headers,
                timeout=timeout,
            )
            resp.raise_for_status()
            results.append({"event_id": event.event_id, "provider": "ntfy", "ok": True, "status_code": resp.status_code})
        except Exception as exc:
            logger.exception("APP_PUSH ntfy failed event_id=%s", event.event_id)
            results.append({"event_id": event.event_id, "provider": "ntfy", "ok": False, "error": repr(exc)})
        if delay > 0:
            time.sleep(delay)
    return results


def _push_bark(events: list[Event], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    server_url = str(cfg.get("server_url", "https://api.day.app")).rstrip("/")
    device_key = _get_secret(cfg.get("device_key"), cfg.get("device_key_env"))
    if not device_key:
        raise ValueError("bark app push requires 'device_key' or 'device_key_env'")

    timeout = int(cfg.get("timeout_seconds", 15))
    delay = float(cfg.get("delay_seconds", 0.2))
    group = str(cfg.get("group", "China News Pusher"))
    sound = str(cfg.get("sound", ""))
    level = str(cfg.get("level", "active"))
    max_body_chars = int(cfg.get("max_body_chars", 1200))

    url = f"{server_url}/{device_key}"
    results: list[dict[str, Any]] = []
    for event in events:
        payload = {
            "title": _truncate(format_event_title(event), 140),
            "body": _truncate(format_event_message(event, include_heading=False), max_body_chars),
            "group": group,
            "level": level,
        }
        if sound:
            payload["sound"] = sound
        if event.url:
            payload["url"] = event.url
        try:
            resp = requests.post(url, json=payload, timeout=timeout)
            resp.raise_for_status()
            results.append({"event_id": event.event_id, "provider": "bark", "ok": True, "status_code": resp.status_code})
        except Exception as exc:
            logger.exception("APP_PUSH bark failed event_id=%s", event.event_id)
            results.append({"event_id": event.event_id, "provider": "bark", "ok": False, "error": repr(exc)})
        if delay > 0:
            time.sleep(delay)
    return results


def _push_pushplus(events: list[Event], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    token = _get_secret(cfg.get("token"), cfg.get("token_env"))
    if not token:
        raise ValueError("pushplus app push requires 'token' or 'token_env'")

    url = str(cfg.get("server_url", "https://www.pushplus.plus/send"))
    timeout = int(cfg.get("timeout_seconds", 15))
    delay = float(cfg.get("delay_seconds", 0.2))
    template = str(cfg.get("template", "html"))
    max_body_chars = int(cfg.get("max_body_chars", 1500))

    results: list[dict[str, Any]] = []
    for event in events:
        content = format_event_message(event, include_heading=False).replace("\n", "<br>") if template == "html" else format_event_message(event, include_heading=False)
        payload = {
            "token": token,
            "title": _truncate(format_event_title(event), 120),
            "content": _truncate(content, max_body_chars),
            "template": template,
        }
        try:
            resp = requests.post(url, json=payload, timeout=timeout)
            resp.raise_for_status()
            results.append({"event_id": event.event_id, "provider": "pushplus", "ok": True, "status_code": resp.status_code})
        except Exception as exc:
            logger.exception("APP_PUSH pushplus failed event_id=%s", event.event_id)
            results.append({"event_id": event.event_id, "provider": "pushplus", "ok": False, "error": repr(exc)})
        if delay > 0:
            time.sleep(delay)
    return results
