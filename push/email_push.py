from __future__ import annotations

import html
import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Any

from models import Event
from process_events.formatter import format_event_message, format_event_title

logger = logging.getLogger(__name__)


def _get_secret(value: str | None = None, env_name: str | None = None) -> str:
    if value:
        return str(value)
    if env_name:
        return os.getenv(env_name, "")
    return ""


def _channel_allows_event(event: Event, cfg: dict[str, Any]) -> bool:
    min_importance = int(cfg.get("min_importance_score", 0) or 0)
    if event.importance_score < min_importance:
        return False
    allowed_types = cfg.get("event_types") or []
    if allowed_types and event.event_type not in set(allowed_types):
        return False
    return True


def _event_to_html(event: Event) -> str:
    secondary = "、".join(event.secondary_event_types) if event.secondary_event_types else "无"
    tags = "、".join(event.event_tags) if event.event_tags else "无"
    link = f'<p><a href="{html.escape(event.url)}">打开原文</a></p>' if event.url else ""
    summary = f"<p><b>摘要：</b>{html.escape(event.summary)}</p>" if event.summary else ""
    return f"""
    <div style="border:1px solid #ddd;border-radius:8px;padding:12px;margin:12px 0;">
      <h3 style="margin:0 0 8px 0;">{html.escape(format_event_title(event))}</h3>
      <p><b>来源：</b>{html.escape(event.source_name)}<br>
      <b>发布时间：</b>{html.escape(event.published_at or '未知时间')}<br>
      <b>分类：</b>{html.escape(event.event_type)} | importance={event.importance_score}/10<br>
      <b>次级类型：</b>{html.escape(secondary)}<br>
      <b>标签：</b>{html.escape(tags)}</p>
      {summary}
      {link}
    </div>
    """


def _build_digest_subject(events: list[Event], cfg: dict[str, Any]) -> str:
    prefix = str(cfg.get("subject_prefix", "[China News Pusher]"))
    if len(events) == 1:
        return f"{prefix} {format_event_title(events[0])}"
    top = max(events, key=lambda e: e.importance_score)
    return f"{prefix} 本轮 {len(events)} 条事件，最高重要性 {top.importance_score}/10"


def _build_digest_text(events: list[Event]) -> str:
    return "\n\n".join(format_event_message(event) for event in events)


def _build_digest_html(events: list[Event]) -> str:
    body = "\n".join(_event_to_html(event) for event in events)
    return f"""
    <html>
      <body style="font-family:Arial, 'Microsoft YaHei', sans-serif; line-height:1.5;">
        <h2>China News Pusher</h2>
        <p>本轮共 {len(events)} 条事件。</p>
        {body}
      </body>
    </html>
    """


def push_email(events: list[Event], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    selected = [event for event in events if _channel_allows_event(event, cfg)]
    if not selected:
        return []

    smtp_cfg = cfg.get("smtp", {})
    host = str(smtp_cfg.get("host", ""))
    port = int(smtp_cfg.get("port", 587))
    username = _get_secret(smtp_cfg.get("username"), smtp_cfg.get("username_env"))
    password = _get_secret(smtp_cfg.get("password"), smtp_cfg.get("password_env"))
    use_tls = bool(smtp_cfg.get("use_tls", True))
    use_ssl = bool(smtp_cfg.get("use_ssl", False))
    timeout = int(smtp_cfg.get("timeout_seconds", 20))

    if not host:
        raise ValueError("email push requires smtp.host")
    if not username:
        raise ValueError("email push requires smtp.username or smtp.username_env")
    if not password:
        raise ValueError("email push requires smtp.password or smtp.password_env")

    recipients = cfg.get("recipients", [])
    if isinstance(recipients, str):
        recipients = [recipients]
    recipients = [str(r).strip() for r in recipients if str(r).strip()]
    if not recipients:
        raise ValueError("email push requires at least one recipient")

    sender_email = str(cfg.get("from_email") or username)
    sender_name = str(cfg.get("from_name", "China News Pusher"))
    from_header = f"{sender_name} <{sender_email}>"

    batch_mode = str(cfg.get("batch_mode", "digest")).lower().strip()
    if batch_mode == "per_event":
        batches = [[event] for event in selected]
    else:
        batches = [selected]

    results: list[dict[str, Any]] = []
    try:
        if use_ssl:
            server = smtplib.SMTP_SSL(host, port, timeout=timeout)
        else:
            server = smtplib.SMTP(host, port, timeout=timeout)
        with server:
            server.ehlo()
            if use_tls and not use_ssl:
                server.starttls()
                server.ehlo()
            server.login(username, password)
            for batch in batches:
                msg = EmailMessage()
                msg["From"] = from_header
                msg["To"] = ", ".join(recipients)
                msg["Subject"] = _build_digest_subject(batch, cfg)
                msg.set_content(_build_digest_text(batch))
                msg.add_alternative(_build_digest_html(batch), subtype="html")
                server.send_message(msg)
                results.append({
                    "provider": "smtp_email",
                    "ok": True,
                    "recipients": recipients,
                    "event_ids": [event.event_id for event in batch],
                    "batch_size": len(batch),
                })
    except Exception as exc:
        logger.exception("EMAIL_PUSH failed")
        results.append({"provider": "smtp_email", "ok": False, "error": repr(exc), "event_ids": [event.event_id for event in selected]})
    return results
