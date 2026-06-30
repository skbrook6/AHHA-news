from __future__ import annotations

from typing import Any

from models import Event


def _impact_label(direction: str) -> str:
    d = (direction or '').lower().strip()
    return {
        'positive': '利多',
        'negative': '利空',
        'mixed': '多空混合',
        'neutral': '中性',
        'uncertain': '不确定',
    }.get(d, '影响待定')


def _asset_name(asset: dict[str, Any]) -> str:
    return str(asset.get('asset_name') or asset.get('symbol') or asset.get('asset_type') or '相关资产').strip()


def _score(asset: dict[str, Any]) -> int:
    try:
        return int(asset.get('impact_score', 0) or 0)
    except Exception:
        return 0


def top_asset_impact(event: Event) -> str:
    assets = [a for a in (event.affected_assets or []) if isinstance(a, dict)]
    if not assets:
        return ''
    assets.sort(key=lambda a: abs(_score(a)), reverse=True)
    a = assets[0]
    return f"{_impact_label(str(a.get('impact_direction', '')))}：{_asset_name(a)}"


def format_assets_line(event: Event, max_items: int = 4) -> str:
    assets = [a for a in (event.affected_assets or []) if isinstance(a, dict)]
    if not assets:
        return ''
    assets.sort(key=lambda a: abs(_score(a)), reverse=True)
    parts = []
    for a in assets[:max_items]:
        direction = _impact_label(str(a.get('impact_direction', '')))
        name = _asset_name(a)
        score = a.get('impact_score', '')
        conf = a.get('confidence', '')
        extra = f"，强度 {score}" if score != '' else ''
        if conf != '':
            extra += f"，置信度 {conf}"
        reason = str(a.get('reason') or '').strip()
        parts.append(f"{direction} {name}{extra}" + (f"：{reason}" if reason else ''))
    return '；'.join(parts)


def format_event_title(event: Event) -> str:
    stock_part = ''
    if event.is_individual_stock and event.stock_symbols:
        stock_part = f" | {','.join(event.stock_symbols[:3])}"
    impact = top_asset_impact(event)
    impact_part = f" | {impact}" if impact else ''
    return f"【{event.event_type}{stock_part}{impact_part} | importance={event.importance_score}/10】{event.title}"


def format_event_message(event: Event, *, include_heading: bool = True) -> str:
    published = event.published_at or '未知时间'
    summary = f"\n摘要：{event.summary}" if event.summary else ''
    url = f"\n链接：{event.url}" if event.url else ''
    secondary = '、'.join(event.secondary_event_types) if event.secondary_event_types else '无'
    tags = '、'.join(event.event_tags) if event.event_tags else '无'
    stocks = ''
    if event.is_individual_stock:
        pairs = []
        for i, symbol in enumerate(event.stock_symbols):
            name = event.stock_names[i] if i < len(event.stock_names) else ''
            pairs.append(f"{name}({symbol})" if name else symbol)
        stocks = f"\n关联个股：{'、'.join(pairs)}"
    markets = f"\n市场：{'、'.join(event.markets)}" if event.markets else ''
    impact_summary = f"\n影响摘要：{event.impact_summary}" if event.impact_summary else ''
    assets_line = format_assets_line(event)
    assets = f"\n资产影响：{assets_line}" if assets_line else ''
    llm = ''
    if event.llm_status:
        llm = f"\nLLM：{event.llm_status}"
        if event.llm_provider or event.llm_model:
            llm += f"（{event.llm_provider}/{event.llm_model}）"
    heading = f"【{event.event_type} | importance={event.importance_score}/10】{event.title}\n" if include_heading else ''
    return (
        f"{heading}"
        f"来源：{event.source_name}\n"
        f"发布时间：{published}\n"
        f"次级类型：{secondary}\n"
        f"命中标签：{tags}"
        f"{stocks}"
        f"{markets}"
        f"{impact_summary}"
        f"{assets}"
        f"{llm}"
        f"{summary}"
        f"{url}"
    )
