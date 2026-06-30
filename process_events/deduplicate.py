from __future__ import annotations

import re
from difflib import SequenceMatcher

from models import Event


def normalize_title(title: str) -> str:
    title = title.lower().strip()
    title = re.sub(r"\s+", "", title)
    title = re.sub(r"[，。、“”‘’：:；;！!？?（）()\[\]【】《》<>|｜-]", "", title)
    return title


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize_title(a), normalize_title(b)).ratio()


def deduplicate_events(events: list[Event], threshold: float = 0.92) -> list[Event]:
    unique: list[Event] = []
    for event in events:
        if not event.title:
            continue
        duplicated = False
        for old in unique:
            if event.url and old.url and event.url == old.url:
                duplicated = True
                break
            if similarity(event.title, old.title) >= threshold:
                duplicated = True
                break
        if not duplicated:
            unique.append(event)
    return unique
