from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from process_events.llm_analyzer import answer_question_with_events
from storage_db import EventDatabase
from utils import load_yaml

cfg = load_yaml("APIs.yaml")
runtime = cfg.get("runtime", {})
api_cfg = runtime.get("api", {})
db_path = api_cfg.get("db_path") or runtime.get("db_path") or "data/events.db"

app = FastAPI(title="AHHA News API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=api_cfg.get("allow_origins", ["*"]),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = Path(__file__).parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def db() -> EventDatabase:
    return EventDatabase(db_path)


class LLMChatRequest(BaseModel):
    question: str = Field(min_length=1)
    event_ids: list[str] = Field(default_factory=list)


@app.get("/", response_class=HTMLResponse)
def root():
    index = STATIC_DIR / "dashboard.html"
    if index.exists():
        return FileResponse(index)
    return HTMLResponse("<h1>AHHA News API</h1><p>Dashboard file not found.</p>")


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard():
    index = STATIC_DIR / "dashboard.html"
    if index.exists():
        return FileResponse(index)
    return HTMLResponse("<h1>Dashboard file not found</h1>")


@app.get("/health")
def health() -> dict:
    llm_cfg = runtime.get("llm", {})
    return {
        "ok": True,
        "db_path": db_path,
        "llm": {
            "enabled": bool(llm_cfg.get("enabled", False)),
            "provider": llm_cfg.get("provider", ""),
            "model": llm_cfg.get("model", ""),
        },
    }


@app.get("/events")
def list_events(
    q: Optional[str] = None,
    event_type: Optional[str] = None,
    market: Optional[str] = None,
    source_id: Optional[str] = None,
    stock_symbol: Optional[str] = None,
    tag: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    min_importance: Optional[int] = Query(default=None, ge=1, le=10),
    max_importance: Optional[int] = Query(default=None, ge=1, le=10),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    database = db()
    try:
        return database.query_events(
            q=q,
            event_type=event_type,
            market=market,
            source_id=source_id,
            stock_symbol=stock_symbol,
            tag=tag,
            date_from=date_from,
            date_to=date_to,
            min_importance=min_importance,
            max_importance=max_importance,
            limit=limit,
            offset=offset,
        )
    finally:
        database.close()


@app.get("/events/{event_id}")
def get_event(event_id: str) -> dict:
    database = db()
    try:
        item = database.get_event(event_id)
        if item is None:
            raise HTTPException(status_code=404, detail="event not found")
        return item
    finally:
        database.close()


@app.get("/filters")
def filters() -> dict:
    database = db()
    try:
        return database.facets()
    finally:
        database.close()


@app.get("/stocks/search")
def search_stocks(q: str = Query(min_length=1), limit: int = Query(default=20, ge=1, le=100)) -> dict:
    database = db()
    try:
        return {"items": database.search_stocks(q, limit=limit)}
    finally:
        database.close()


@app.post("/llm/chat")
def llm_chat(req: LLMChatRequest) -> dict:
    database = db()
    try:
        selected_events = database.get_events(req.event_ids)
    finally:
        database.close()
    try:
        answer = answer_question_with_events(req.question, selected_events, runtime.get("llm", {}))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"answer": answer, "event_count": len(selected_events), "event_ids": req.event_ids}
