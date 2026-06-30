from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from models import Event
from process_events.llm_client import LLMClient, load_llm_config
from process_events.importance_boost import load_importance_boost_config, render_interest_profile_for_prompt

logger = logging.getLogger(__name__)

EVENT_TYPES = [
    "monetary_policy", "fiscal_policy", "statistics", "regulation", "policy_general",
    "company_earnings", "company_action", "individual_stock", "commodity_energy",
    "commodity_metal", "commodity_agriculture", "geopolitics", "natural_disaster",
    "technology_industry", "market_commentary", "legal_crime", "sports_event", "education_event", "other",
]

DEFAULT_EVENT_ANALYSIS_PROMPT = """你是金融新闻分类与资产影响分析助手。只输出严格 JSON，不要输出 Markdown，不要输出解释性长文。
你的任务：在新闻进入推送前，校验其真实分类、重要性、是否真的涉及个股，以及该新闻可能影响的资产。
不要因为文本里出现普通词语如“理想”“苹果”“微软”“LI”等就判断为个股；只有新闻实质讨论上市公司、股票、公告、财报、股价、监管处罚、产品/订单/并购等公司相关信息时，才归为 individual_stock。
影响方向使用 positive/negative/mixed/neutral/uncertain，impact_score 使用 -3 到 3，confidence 使用 0 到 1。affected_assets 至少给出 1 个最相关资产；如果确实没有可交易资产，给出 asset_type=other, asset_name="无明确资产", impact_direction=neutral。impact_summary 必须是适合直接推送的简短中文句子，格式尽量包含“利多/利空/中性/不确定 + 资产/市场”。

允许的 event_type：
{event_types}

输出 JSON schema 示例：
{schema_json}

用户当前阶段性关注主题：
{user_interest_profile}

如果新闻与上述关注主题直接相关，可以适当提高 importance_score，并保留相关 event_tags。
但不要因为关键词偶然出现就提高分数；必须判断新闻主题本身是否相关。

待分析新闻 JSON：
{event_json}
"""

DEFAULT_CHAT_PROMPT = """你是金融新闻研究助手。基于用户勾选的新闻回答问题。回答要清晰、可操作；如果信息不足，请明确说明。不要编造事实。

用户问题：
{question}

已选新闻 JSON：
{events_json}
"""


def _read_prompt_template(path_value: str | None, default_text: str) -> str:
    if not path_value:
        return default_text
    path = Path(path_value)
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        return path.read_text(encoding="utf-8")
    except Exception as exc:
        logger.warning("Failed to read prompt file %s, using default prompt. error=%r", path, exc)
        return default_text


def _render_template(template: str, variables: dict[str, Any]) -> str:
    # 使用 str.format，prompt 文件里如果需要字面量大括号，请写成 {{ 和 }}。
    try:
        return template.format(**variables)
    except KeyError as exc:
        logger.warning("Prompt template missing variable %s; using safe replacement fallback", exc)
        text = template
        for key, value in variables.items():
            text = text.replace("{" + key + "}", str(value))
        return text


def _schema_json() -> str:
    schema = {
        "event_type": "one of allowed event types",
        "secondary_event_types": ["other relevant event types"],
        "importance_score": "integer 1-10; 1 very low, 10 market-moving",
        "event_tags": ["short tags in Chinese or English"],
        "is_individual_stock": "boolean",
        "stock_symbols": ["e.g. 00700.HK, 600519.SH, NVDA.US; empty if not real stock news"],
        "stock_names": ["company names; empty if not real stock news"],
        "markets": ["CN/HK/US/FX/RATES/COMMODITY/GLOBAL"],
        "affected_assets": [
            {
                "asset_type": "stock/index/fx/rates/commodity/sector/crypto/other",
                "asset_name": "asset name",
                "symbol": "optional symbol",
                "market": "CN/HK/US/FX/RATES/COMMODITY/GLOBAL",
                "impact_direction": "positive/negative/mixed/neutral/uncertain",
                "impact_score": "integer -3..3",
                "confidence": "number 0..1",
                "reason": "short reason",
            }
        ],
        "impact_summary": "one short Chinese push-ready sentence, e.g. 利多原油、利空航空股；或 中性：无明确交易资产",
        "classification_reason": "short reason; mention if correcting rule-based false positive",
        "confidence": "number 0..1",
    }
    return json.dumps(schema, ensure_ascii=False)


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text, flags=re.I).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, flags=re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def _event_for_prompt(event: Event) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "source_name": event.source_name,
        "title": event.title,
        "summary": event.summary[:1200],
        "content": event.content[:1200],
        "published_at": event.published_at,
        "rule_event_type": event.event_type,
        "rule_secondary_event_types": event.secondary_event_types,
        "rule_importance_score": event.importance_score,
        "rule_stock_symbols": event.stock_symbols,
        "rule_stock_names": event.stock_names,
        "rule_tags": event.event_tags[:30],
    }


def _build_event_analysis_messages(event: Event, llm_cfg: dict[str, Any]) -> list[dict[str, str]]:
    template = _read_prompt_template(llm_cfg.get("event_analysis_prompt"), DEFAULT_EVENT_ANALYSIS_PROMPT)
    boost_cfg = load_importance_boost_config(llm_cfg.get("importance_boosts_path") or llm_cfg.get("user_interest_profile_path"))
    user_prompt = _render_template(template, {
        "event_types": ", ".join(EVENT_TYPES),
        "schema_json": _schema_json(),
        "event_json": json.dumps(_event_for_prompt(event), ensure_ascii=False),
        "user_interest_profile": render_interest_profile_for_prompt(boost_cfg),
    })
    # prompt 文件已经包含完整任务说明，因此 system 只保留最小约束。
    return [
        {"role": "system", "content": "你必须只输出严格 JSON，不要输出 Markdown 或额外解释。"},
        {"role": "user", "content": user_prompt},
    ]


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if value in (None, ""):
        return []
    return [value]


def _clean_event_type(value: Any) -> str:
    text = str(value or "other").strip()
    return text if text in EVENT_TYPES else "other"


def apply_llm_result(event: Event, result: dict[str, Any], *, provider: str, model: str) -> Event:
    previous_type = event.event_type
    event.event_type = _clean_event_type(result.get("event_type"))
    event.secondary_event_types = list(dict.fromkeys(str(x) for x in _as_list(result.get("secondary_event_types")) if str(x).strip()))[:8]
    try:
        event.importance_score = max(1, min(10, int(result.get("importance_score", event.importance_score))))
    except Exception:
        pass

    event.event_tags = list(dict.fromkeys([str(x).strip() for x in _as_list(result.get("event_tags")) if str(x).strip()]))[:30]
    event.is_individual_stock = bool(result.get("is_individual_stock", event.event_type == "individual_stock"))
    event.stock_symbols = list(dict.fromkeys(str(x).strip().upper() for x in _as_list(result.get("stock_symbols")) if str(x).strip()))[:20]
    event.stock_names = list(dict.fromkeys(str(x).strip() for x in _as_list(result.get("stock_names")) if str(x).strip()))[:20]
    event.company_names = list(dict.fromkeys(event.stock_names))
    event.markets = list(dict.fromkeys(str(x).strip().upper() for x in _as_list(result.get("markets")) if str(x).strip()))[:10]

    if not event.is_individual_stock:
        event.stock_symbols = []
        event.stock_names = []
        event.company_names = []
        if event.event_type == "individual_stock":
            event.event_type = "other"
    elif event.event_type != "individual_stock":
        event.secondary_event_types = list(dict.fromkeys([event.event_type, *event.secondary_event_types]))
        event.event_type = "individual_stock"

    event.frontend_tags = list(dict.fromkeys([*event.event_tags, *event.markets, *event.stock_symbols]))[:40]
    assets = result.get("affected_assets")
    event.affected_assets = assets if isinstance(assets, list) else []
    event.impact_summary = str(result.get("impact_summary") or "").strip()
    event.classification_reason = str(result.get("classification_reason") or event.classification_reason or "").strip()
    try:
        event.llm_confidence = float(result.get("confidence")) if result.get("confidence") is not None else None
    except Exception:
        event.llm_confidence = None
    event.llm_status = "ok"
    event.llm_provider = provider
    event.llm_model = model
    event.raw.setdefault("llm_analysis", {})
    event.raw["llm_analysis"].update({"result": result, "previous_rule_event_type": previous_type})
    return event


def analyze_event_with_llm(event: Event, llm_cfg: dict[str, Any]) -> Event:
    cfg = load_llm_config(llm_cfg)
    if not cfg.enabled:
        event.llm_status = "skipped"
        return event
    client = LLMClient(cfg)
    try:
        content = client.chat(
            _build_event_analysis_messages(event, llm_cfg),
            temperature=cfg.temperature,
        )
        result = _extract_json(content)
        return apply_llm_result(event, result, provider=cfg.provider, model=cfg.model)
    except Exception as exc:
        event.llm_status = "error"
        event.llm_provider = cfg.provider
        event.llm_model = cfg.model
        event.raw.setdefault("llm_analysis", {})
        event.raw["llm_analysis"].update({"error": repr(exc)})
        logger.warning("LLM analysis failed event_id=%s title=%s error=%r", event.event_id, event.title[:80], exc)
        return event


def analyze_events_with_llm(
    events: list[Event],
    llm_cfg: dict[str, Any] | None,
    *,
    force_all: bool = False,
) -> list[Event]:
    cfg = llm_cfg or {}
    if not bool(cfg.get("enabled", False)):
        for e in events:
            e.llm_status = "skipped"
        return events

    # v10.1+: push 前校验。force_all=True 时，所有即将推送的候选新闻都必须跑一遍 LLM，
    # 避免 max_events_per_round 导致部分新闻 LLM:skipped 但仍然推送。
    max_events = len(events) if force_all else int(cfg.get("max_events_per_round", 30))
    min_score = 1 if force_all else int(cfg.get("min_rule_importance_for_llm", 1))
    out: list[Event] = []
    analyzed = 0
    for event in events:
        if analyzed < max_events and int(event.importance_score) >= min_score:
            out.append(analyze_event_with_llm(event, cfg))
            analyzed += 1
        else:
            event.llm_status = "skipped"
            out.append(event)
    return out


def answer_question_with_events(question: str, events: list[dict[str, Any]], llm_cfg: dict[str, Any]) -> str:
    cfg = load_llm_config(llm_cfg)
    if not cfg.enabled:
        raise RuntimeError("LLM is disabled. Set runtime.llm.enabled=true in APIs.yaml.")
    client = LLMClient(cfg)
    compact_events = []
    for e in events[:20]:
        compact_events.append({
            "event_id": e.get("event_id"),
            "title": e.get("title"),
            "summary": (e.get("summary") or "")[:1000],
            "source_name": e.get("source_name"),
            "published_at": e.get("published_at"),
            "event_type": e.get("event_type"),
            "importance_score": e.get("importance_score"),
            "impact_summary": e.get("impact_summary"),
            "affected_assets": e.get("affected_assets", []),
            "url": e.get("url"),
        })
    template = _read_prompt_template(llm_cfg.get("chat_prompt"), DEFAULT_CHAT_PROMPT)
    user_prompt = _render_template(template, {
        "question": question,
        "events_json": json.dumps(compact_events, ensure_ascii=False),
    })
    messages = [
        {"role": "system", "content": "你是金融新闻研究助手。不要编造事实。"},
        {"role": "user", "content": user_prompt},
    ]
    return client.chat(messages, temperature=cfg.temperature)
