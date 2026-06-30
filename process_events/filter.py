from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from models import Event

MISSING_TIME_VALUES = {"", "unknown", "未知", "未知时间", "none", "null", "n/a"}


@dataclass(slots=True)
class FilterResult:
    kept: list[Event]
    missing_time: list[Event]
    low_importance: list[Event]
    too_old: list[Event]

    @property
    def total_filtered(self) -> int:
        return len(self.missing_time) + len(self.low_importance) + len(self.too_old)


def parse_event_datetime(value: str | None) -> datetime | None:
    """Parse common RSS datetime strings into timezone-aware datetimes.

    Returns None when the value is missing or not parseable.
    """
    text = (value or "").strip()
    if text.lower() in MISSING_TIME_VALUES:
        return None

    candidates = [text]
    if text.endswith("Z"):
        candidates.append(text[:-1] + "+00:00")

    for candidate in candidates:
        try:
            dt = datetime.fromisoformat(candidate)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except Exception:
            pass

    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def has_event_time(event: Event) -> bool:
    return parse_event_datetime(event.published_at) is not None


def event_age_days(event: Event, *, now: datetime | None = None) -> float | None:
    dt = parse_event_datetime(event.published_at)
    if dt is None:
        return None
    now = now or datetime.now(timezone.utc)
    return (now - dt.astimezone(timezone.utc)).total_seconds() / 86400


def filter_events(
    events: list[Event],
    *,
    require_published_at: bool = True,
    min_importance_score: int = 2,
    max_event_age_days: int | None = 3,
    now: datetime | None = None,
) -> FilterResult:
    """Filter low-quality events before pushing.

    Order matters:
    1. Drop missing-time events first.
    2. Drop stale events from the remaining events.
    3. Drop low-importance events from the remaining events.

    This makes the log counts easier to interpret and avoids double-counting.
    """
    now = now or datetime.now(timezone.utc)

    kept: list[Event] = []
    missing_time: list[Event] = []
    low_importance: list[Event] = []
    too_old: list[Event] = []

    for event in events:
        dt = parse_event_datetime(event.published_at)
        if require_published_at and dt is None:
            missing_time.append(event)
            continue

        if max_event_age_days is not None and dt is not None:
            age_days = (now - dt.astimezone(timezone.utc)).total_seconds() / 86400
            if age_days > max_event_age_days:
                too_old.append(event)
                continue

        if event.importance_score < min_importance_score:
            low_importance.append(event)
            continue

        kept.append(event)

    return FilterResult(kept=kept, missing_time=missing_time, low_importance=low_importance, too_old=too_old)
