from __future__ import annotations

import logging
from typing import Any

from models import Event
from push.app_push import push_app
from push.console import push_console
from push.email_push import push_email
from push.webhook import push_webhook

logger = logging.getLogger(__name__)


def push_events(events: list[Event], push_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Push events to all enabled channels and return per-channel results."""
    if not events:
        return []

    all_results: list[dict[str, Any]] = []
    for channel in push_cfg.get("channels", []):
        if not channel.get("enabled", False):
            continue
        channel_type = channel.get("type")
        try:
            if channel_type == "console":
                push_console(events)
                result = {"channel_type": "console", "ok": True, "event_count": len(events)}
                all_results.append(result)
            elif channel_type == "webhook":
                push_webhook(events, channel)
                result = {"channel_type": "webhook", "ok": True, "event_count": len(events)}
                all_results.append(result)
            elif channel_type == "app":
                results = push_app(events, channel)
                all_results.append({
                    "channel_type": "app",
                    "provider": channel.get("provider", ""),
                    "ok": all(item.get("ok", False) for item in results) if results else True,
                    "event_count": len(results),
                    "details": results,
                })
            elif channel_type == "email":
                results = push_email(events, channel)
                all_results.append({
                    "channel_type": "email",
                    "provider": "smtp",
                    "ok": all(item.get("ok", False) for item in results) if results else True,
                    "event_count": sum(int(item.get("batch_size", 0)) for item in results if item.get("ok")),
                    "details": results,
                })
            else:
                raise ValueError(f"Unsupported push channel: {channel_type}")
        except Exception as exc:
            logger.exception("PUSH channel failed type=%s", channel_type)
            all_results.append({"channel_type": channel_type, "ok": False, "error": repr(exc), "event_count": 0})
    return all_results
