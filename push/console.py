from __future__ import annotations

from models import Event
from process_events.formatter import format_event_message


def push_console(events: list[Event]) -> None:
    for event in events:
        print("\n" + "=" * 80)
        print(format_event_message(event))
