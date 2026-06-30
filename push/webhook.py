from __future__ import annotations

import logging
from typing import Any

import requests

from models import Event
from process_events.formatter import format_event_message

logger = logging.getLogger(__name__)


def push_webhook(events: list[Event], channel_cfg: dict[str, Any]) -> None:
    url = channel_cfg.get("url")
    if not url:
        logger.warning("Webhook enabled but url is empty; skipped.")
        return
    timeout = channel_cfg.get("timeout_seconds", 10)
    for event in events:
        payload = {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "secondary_event_types": event.secondary_event_types,
            "event_tags": event.event_tags,
            "importance_score": event.importance_score,
            "classification_reason": event.classification_reason,
            "source": event.source_name,
            "title": event.title,
            "url": event.url,
            "message": format_event_message(event),
        }
        r = requests.post(url, json=payload, timeout=timeout)
        r.raise_for_status()
