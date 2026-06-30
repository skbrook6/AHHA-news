from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from models import Event


@dataclass(frozen=True)
class EventTypeRule:
    label: str
    keywords: tuple[str, ...]
    priority: int
    description: str


# 更专业的事件类型体系。
# 说明：目前仍是“规则 + 权重”的本地分类，不依赖 LLM，不需要 API Key。
EVENT_TYPE_RULES: list[EventTypeRule] = [
    EventTypeRule(
        "monetary_policy",
        ("央行", "人民银行", "中国人民银行", "降准", "降息", "加息", "利率", "mlf", "lpr", "逆回购", "公开市场操作", "货币政策"),
        100,
        "央行、利率、流动性、货币政策",
    ),
    EventTypeRule(
        "fiscal_policy",
        ("财政部", "财政政策", "专项债", "国债", "赤字", "预算", "税收", "减税", "退税", "补贴"),
        95,
        "财政部、预算、国债、税收、补贴",
    ),
    EventTypeRule(
        "statistics",
        ("统计局", "cpi", "ppi", "gdp", "pmi", "社融", "社会融资", "工业增加值", "固定资产投资", "零售销售", "进出口", "失业率"),
        90,
        "宏观经济数据和官方统计",
    ),
    EventTypeRule(
        "regulation",
        ("监管", "证监会", "上交所", "深交所", "北交所", "交易所", "问询函", "处罚", "立案", "通报", "整治", "合规", "反垄断"),
        88,
        "监管、处罚、问询、合规与市场规则",
    ),
    EventTypeRule(
        "policy_general",
        ("国务院", "发改委", "工信部", "商务部", "外交部", "政策", "条例", "办法", "意见", "通知", "方案", "会议", "部委"),
        82,
        "政府部门政策、会议、制度文件",
    ),
    EventTypeRule(
        "company_earnings",
        ("业绩", "财报", "营收", "净利润", "亏损", "盈利", "预增", "预减", "年报", "季报", "中报"),
        78,
        "公司业绩、财报和盈利变化",
    ),
    EventTypeRule(
        "company_action",
        ("并购", "重组", "收购", "股权", "增持", "减持", "回购", "ipo", "上市", "停牌", "复牌", "融资", "定增"),
        76,
        "公司资本运作、上市、股权变化",
    ),
    EventTypeRule(
        "commodity_energy",
        ("原油", "石油", "天然气", "煤炭", "电力", "能源", "光伏", "风电", "锂", "碳酸锂", "opec"),
        72,
        "能源、油气、电力、新能源产业链",
    ),
    EventTypeRule(
        "commodity_metal",
        ("黄金", "白银", "铜", "铝", "镍", "锌", "铁矿", "钢铁", "稀土", "有色金属"),
        70,
        "金属、贵金属、黑色与有色商品",
    ),
    EventTypeRule(
        "commodity_agriculture",
        ("大豆", "玉米", "小麦", "棉花", "猪肉", "生猪", "粮食", "农产品", "农业农村部"),
        68,
        "农产品、粮食、生猪等农业商品",
    ),
    EventTypeRule(
        "geopolitics",
        ("美国", "欧盟", "俄罗斯", "乌克兰", "中东", "伊朗", "以色列", "关税", "制裁", "外交", "军演", "冲突", "战争", "选举"),
        66,
        "国际政治、外交、地缘冲突、贸易摩擦",
    ),
    EventTypeRule(
        "natural_disaster",
        ("地震", "台风", "暴雨", "洪水", "山火", "火灾", "高温", "寒潮", "灾害", "泥石流", "海啸"),
        64,
        "自然灾害与极端天气",
    ),
    EventTypeRule(
        "technology_industry",
        ("人工智能", "ai", "芯片", "半导体", "算力", "数据中心", "机器人", "新能源车", "电池", "低空经济", "卫星", "量子"),
        62,
        "科技、产业趋势和新兴产业",
    ),
    EventTypeRule(
        "market_commentary",
        ("a股", "港股", "美股", "人民币汇率", "上证指数", "深证成指", "创业板", "恒生指数", "债市", "外汇", "期货"),
        58,
        "股票、债券、外汇、期货等市场行情",
    ),
    EventTypeRule(
        "legal_crime",
        ("法院", "检察院", "判决", "案件", "违法", "犯罪", "逮捕", "起诉", "审判"),
        50,
        "司法、案件、违法犯罪",
    ),
]

# 重要性加分词。只是初步过滤，不代表最终投资价值判断。
IMPORTANCE_KEYWORDS: dict[str, int] = {
    "突发": 4,
    "重磅": 4,
    "国务院": 3,
    "央行": 3,
    "中国人民银行": 3,
    "证监会": 3,
    "财政部": 3,
    "统计局": 2,
    "降准": 4,
    "降息": 4,
    "加息": 4,
    "制裁": 3,
    "关税": 3,
    "战争": 4,
    "地震": 2,
    "台风": 2,
    "上市公司": 2,
    "停牌": 2,
    "并购": 2,
}


def _normalize_text(text: str) -> str:
    text = text.lower()
    text = re.sub(r"\s+", " ", text)
    return text


def _matched_keywords(text: str, keywords: tuple[str, ...]) -> list[str]:
    return [kw for kw in keywords if kw.lower() in text]


def classify_event(event: Event) -> Event:
    text = _normalize_text(f"{event.title} {event.summary} {event.content}")

    scores: dict[str, int] = defaultdict(int)
    matched_by_label: dict[str, list[str]] = {}
    descriptions: dict[str, str] = {}

    for rule in EVENT_TYPE_RULES:
        matched = _matched_keywords(text, rule.keywords)
        if matched:
            # 分数 = 规则优先级 + 命中数量奖励。优先级保证监管/央行等比普通公司词更靠前。
            scores[rule.label] += rule.priority + len(matched) * 5
            matched_by_label[rule.label] = matched
            descriptions[rule.label] = rule.description

    if not scores:
        event.event_type = "other"
        event.secondary_event_types = []
        event.event_tags = []
        event.importance_score = 1
        event.classification_reason = "未命中本地关键词规则"
        return event

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    primary = ranked[0][0]
    secondary = [label for label, _ in ranked[1:4]]

    tags: list[str] = []
    for label, _ in ranked[:4]:
        tags.extend(matched_by_label.get(label, [])[:4])

    importance = 1
    for kw, bonus in IMPORTANCE_KEYWORDS.items():
        if kw.lower() in text:
            importance += bonus
    if primary in {"monetary_policy", "fiscal_policy", "statistics", "regulation", "geopolitics"}:
        importance += 1
    importance = max(1, min(10, importance))

    reason_parts = []
    for label, score in ranked[:3]:
        kws = "、".join(matched_by_label.get(label, [])[:5])
        reason_parts.append(f"{label}(score={score}, keywords={kws})")

    event.event_type = primary
    event.secondary_event_types = secondary
    event.event_tags = list(dict.fromkeys(tags))
    event.importance_score = importance
    event.classification_reason = "; ".join(reason_parts)

    # 保存更多解释信息，方便后续排查。
    event.raw.setdefault("classification", {})
    event.raw["classification"].update(
        {
            "primary_description": descriptions.get(primary, ""),
            "matched_by_label": matched_by_label,
            "scores": dict(scores),
        }
    )
    return event


def classify_events(events: list[Event]) -> list[Event]:
    return [classify_event(e) for e in events]
