from __future__ import annotations

import json
import sqlite3
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Any

from models import Event
from process_events.filter import parse_event_datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    source_id TEXT,
    source_name TEXT,
    title TEXT NOT NULL,
    url TEXT,
    summary TEXT,
    content TEXT,
    published_at TEXT,
    published_ts REAL,
    discovered_at TEXT,
    event_type TEXT,
    secondary_event_types TEXT,
    event_tags TEXT,
    importance_score INTEGER,
    classification_reason TEXT,
    markets TEXT,
    stock_symbols TEXT,
    stock_names TEXT,
    company_names TEXT,
    is_individual_stock INTEGER,
    frontend_tags TEXT,
    llm_status TEXT,
    llm_provider TEXT,
    llm_model TEXT,
    llm_confidence REAL,
    impact_summary TEXT,
    affected_assets TEXT,
    country TEXT,
    language TEXT,
    raw_json TEXT,
    full_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_published_ts ON events(published_ts DESC);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type);
CREATE INDEX IF NOT EXISTS idx_events_importance ON events(importance_score);
CREATE INDEX IF NOT EXISTS idx_events_source ON events(source_id);
CREATE INDEX IF NOT EXISTS idx_events_individual_stock ON events(is_individual_stock);
CREATE INDEX IF NOT EXISTS idx_events_llm_status ON events(llm_status);
"""

NEW_COLUMNS: dict[str, str] = {
    "llm_status": "TEXT",
    "llm_provider": "TEXT",
    "llm_model": "TEXT",
    "llm_confidence": "REAL",
    "impact_summary": "TEXT",
    "affected_assets": "TEXT",
}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _published_ts(value: str) -> float | None:
    dt = parse_event_datetime(value)
    return dt.timestamp() if dt else None


def _parse_filter_time(value: str | None, *, end_of_day: bool = False) -> float | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        if len(text) == 10 and text[4] == '-' and text[7] == '-':
            d = datetime.fromisoformat(text).date()
            dt = datetime.combine(d, time.max if end_of_day else time.min, tzinfo=timezone.utc)
            return dt.timestamp()
        if text.endswith('Z'):
            text = text[:-1] + '+00:00'
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


class EventDatabase:
    def __init__(self, path: str | Path = "data/events.db") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(events)").fetchall()}
        for name, col_type in NEW_COLUMNS.items():
            if name not in columns:
                self.conn.execute(f"ALTER TABLE events ADD COLUMN {name} {col_type}")

    def close(self) -> None:
        self.conn.close()

    def upsert_events(self, events: list[Event]) -> None:
        if not events:
            return
        rows = []
        for e in events:
            d = e.to_dict()
            rows.append(
                (
                    e.event_id,
                    e.source_id,
                    e.source_name,
                    e.title,
                    e.url,
                    e.summary,
                    e.content,
                    e.published_at,
                    _published_ts(e.published_at),
                    e.discovered_at,
                    e.event_type,
                    _json(e.secondary_event_types),
                    _json(e.event_tags),
                    int(e.importance_score),
                    e.classification_reason,
                    _json(e.markets),
                    _json(e.stock_symbols),
                    _json(e.stock_names),
                    _json(e.company_names),
                    1 if e.is_individual_stock else 0,
                    _json(e.frontend_tags),
                    e.llm_status,
                    e.llm_provider,
                    e.llm_model,
                    e.llm_confidence,
                    e.impact_summary,
                    _json(e.affected_assets),
                    e.country,
                    e.language,
                    _json(e.raw),
                    _json(d),
                )
            )
        self.conn.executemany(
            """
            INSERT INTO events (
                event_id, source_id, source_name, title, url, summary, content,
                published_at, published_ts, discovered_at, event_type,
                secondary_event_types, event_tags, importance_score, classification_reason,
                markets, stock_symbols, stock_names, company_names, is_individual_stock,
                frontend_tags, llm_status, llm_provider, llm_model, llm_confidence,
                impact_summary, affected_assets, country, language, raw_json, full_json
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(event_id) DO UPDATE SET
                source_id=excluded.source_id,
                source_name=excluded.source_name,
                title=excluded.title,
                url=excluded.url,
                summary=excluded.summary,
                content=excluded.content,
                published_at=excluded.published_at,
                published_ts=excluded.published_ts,
                discovered_at=excluded.discovered_at,
                event_type=excluded.event_type,
                secondary_event_types=excluded.secondary_event_types,
                event_tags=excluded.event_tags,
                importance_score=excluded.importance_score,
                classification_reason=excluded.classification_reason,
                markets=excluded.markets,
                stock_symbols=excluded.stock_symbols,
                stock_names=excluded.stock_names,
                company_names=excluded.company_names,
                is_individual_stock=excluded.is_individual_stock,
                frontend_tags=excluded.frontend_tags,
                llm_status=excluded.llm_status,
                llm_provider=excluded.llm_provider,
                llm_model=excluded.llm_model,
                llm_confidence=excluded.llm_confidence,
                impact_summary=excluded.impact_summary,
                affected_assets=excluded.affected_assets,
                country=excluded.country,
                language=excluded.language,
                raw_json=excluded.raw_json,
                full_json=excluded.full_json
            """,
            rows,
        )
        self.conn.commit()

    def query_events(
        self,
        *,
        q: str | None = None,
        event_type: str | None = None,
        market: str | None = None,
        source_id: str | None = None,
        stock_symbol: str | None = None,
        tag: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        min_importance: int | None = None,
        max_importance: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if q:
            clauses.append("(title LIKE ? OR summary LIKE ? OR content LIKE ? OR event_tags LIKE ? OR stock_names LIKE ? OR stock_symbols LIKE ? OR impact_summary LIKE ? OR affected_assets LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like, like, like, like, like, like])
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        if market:
            clauses.append("markets LIKE ?")
            params.append(f"%{market.upper()}%")
        if source_id:
            clauses.append("source_id = ?")
            params.append(source_id)
        if stock_symbol:
            clauses.append("stock_symbols LIKE ?")
            params.append(f"%{stock_symbol.upper()}%")
        if tag:
            clauses.append("(event_tags LIKE ? OR frontend_tags LIKE ? OR secondary_event_types LIKE ? OR event_type = ? OR affected_assets LIKE ?)")
            tag_like = f"%{tag}%"
            params.extend([tag_like, tag_like, tag_like, tag, tag_like])
        from_ts = _parse_filter_time(date_from, end_of_day=False)
        if from_ts is not None:
            clauses.append("published_ts >= ?")
            params.append(from_ts)
        to_ts = _parse_filter_time(date_to, end_of_day=True)
        if to_ts is not None:
            clauses.append("published_ts <= ?")
            params.append(to_ts)
        if min_importance is not None:
            clauses.append("importance_score >= ?")
            params.append(int(min_importance))
        if max_importance is not None:
            clauses.append("importance_score <= ?")
            params.append(int(max_importance))

        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        total = self.conn.execute(f"SELECT COUNT(*) FROM events {where}", params).fetchone()[0]
        rows = self.conn.execute(
            f"SELECT full_json FROM events {where} ORDER BY published_ts DESC NULLS LAST, discovered_at DESC LIMIT ? OFFSET ?",
            [*params, int(limit), int(offset)],
        ).fetchall()
        return {"total": total, "limit": limit, "offset": offset, "items": [json.loads(r[0]) for r in rows]}

    def get_event(self, event_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT full_json FROM events WHERE event_id = ?", (event_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def get_events(self, event_ids: list[str]) -> list[dict[str, Any]]:
        if not event_ids:
            return []
        placeholders = ",".join("?" for _ in event_ids)
        rows = self.conn.execute(f"SELECT full_json FROM events WHERE event_id IN ({placeholders})", event_ids).fetchall()
        by_id = {json.loads(r[0]).get("event_id"): json.loads(r[0]) for r in rows}
        return [by_id[eid] for eid in event_ids if eid in by_id]

    def facets(self) -> dict[str, Any]:
        def pairs(sql: str) -> list[dict[str, Any]]:
            return [{"value": r[0], "count": r[1]} for r in self.conn.execute(sql).fetchall() if r[0]]

        sources = [
            {"value": r[0], "label": r[1] or r[0], "count": r[2]}
            for r in self.conn.execute(
                "SELECT source_id, MAX(source_name), COUNT(*) FROM events GROUP BY source_id ORDER BY COUNT(*) DESC"
            ).fetchall()
            if r[0]
        ]

        tags: dict[str, int] = {}
        markets: dict[str, int] = {}
        symbols: dict[str, int] = {}
        stock_names: dict[str, str] = {}
        for r in self.conn.execute("SELECT event_tags, frontend_tags, markets, stock_symbols, stock_names, affected_assets FROM events").fetchall():
            for col in (r[0], r[1]):
                try:
                    values = json.loads(col or "[]")
                except Exception:
                    values = []
                for value in values:
                    if value:
                        tags[str(value)] = tags.get(str(value), 0) + 1
            try:
                m_values = json.loads(r[2] or "[]")
            except Exception:
                m_values = []
            for value in m_values:
                if value:
                    markets[str(value)] = markets.get(str(value), 0) + 1
            try:
                s_values = json.loads(r[3] or "[]")
                n_values = json.loads(r[4] or "[]")
            except Exception:
                s_values, n_values = [], []
            for i, symbol in enumerate(s_values):
                if symbol:
                    symbol = str(symbol)
                    symbols[symbol] = symbols.get(symbol, 0) + 1
                    if i < len(n_values):
                        stock_names[symbol] = str(n_values[i])
            try:
                assets = json.loads(r[5] or "[]")
            except Exception:
                assets = []
            for asset in assets if isinstance(assets, list) else []:
                if isinstance(asset, dict):
                    for key in ("asset_name", "symbol", "market", "asset_type", "impact_direction"):
                        val = asset.get(key)
                        if val:
                            tags[str(val)] = tags.get(str(val), 0) + 1

        return {
            "event_types": pairs("SELECT event_type, COUNT(*) FROM events GROUP BY event_type ORDER BY COUNT(*) DESC"),
            "sources": sources,
            "markets": [{"value": k, "count": v} for k, v in sorted(markets.items(), key=lambda x: (-x[1], x[0]))],
            "tags": [{"value": k, "count": v} for k, v in sorted(tags.items(), key=lambda x: (-x[1], x[0]))[:300]],
            "stock_symbols": [
                {"value": k, "label": f"{k} {stock_names.get(k, '')}".strip(), "count": v}
                for k, v in sorted(symbols.items(), key=lambda x: (-x[1], x[0]))[:200]
            ],
        }

    def search_stocks(self, q: str, limit: int = 20) -> list[dict[str, Any]]:
        like = f"%{q}%"
        rows = self.conn.execute(
            """
            SELECT stock_symbols, stock_names, markets, COUNT(*) AS c
            FROM events
            WHERE stock_symbols LIKE ? OR stock_names LIKE ?
            GROUP BY stock_symbols, stock_names, markets
            ORDER BY c DESC
            LIMIT ?
            """,
            (like, like, int(limit)),
        ).fetchall()
        items = []
        for r in rows:
            symbols = json.loads(r[0])
            names = json.loads(r[1])
            markets = json.loads(r[2])
            for i, symbol in enumerate(symbols):
                items.append({"symbol": symbol, "name": names[i] if i < len(names) else symbol, "market": markets[i] if i < len(markets) else "", "event_count": r[3]})
        return items[:limit]
