from __future__ import annotations

from dataclasses import dataclass, asdict, field
from datetime import datetime, timezone
from typing import Any


@dataclass(slots=True)
class Event:
    event_id: str
    source_id: str
    source_name: str
    title: str
    url: str
    summary: str = ""
    content: str = ""
    author: str = ""
    published_at: str = ""
    discovered_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    # 规则/LLM 分类字段。event_type 是主分类，secondary_event_types 是补充分类。
    event_type: str = "unknown"
    secondary_event_types: list[str] = field(default_factory=list)
    event_tags: list[str] = field(default_factory=list)
    importance_score: int = 1
    classification_reason: str = ""

    # 前端检索 / 个股新闻所需结构化字段。
    markets: list[str] = field(default_factory=list)
    stock_symbols: list[str] = field(default_factory=list)
    stock_names: list[str] = field(default_factory=list)
    company_names: list[str] = field(default_factory=list)
    is_individual_stock: bool = False
    frontend_tags: list[str] = field(default_factory=list)

    # v10: LLM 事件理解与资产影响分析字段。
    llm_status: str = "not_run"  # not_run / ok / skipped / error
    llm_provider: str = ""
    llm_model: str = ""
    llm_confidence: float | None = None
    impact_summary: str = ""
    affected_assets: list[dict[str, Any]] = field(default_factory=list)

    country: str = ""
    language: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
