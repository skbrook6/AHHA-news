from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from models import Event


@dataclass(frozen=True)
class StockRecord:
    symbol: str
    name: str
    market: str
    aliases: tuple[str, ...] = ()


DEFAULT_STOCKS: tuple[StockRecord, ...] = (
    # CN A-share examples / high-frequency names. Full universe can be replaced by data/stocks.csv.
    StockRecord("600519.SH", "贵州茅台", "CN", ("茅台",)),
    StockRecord("601318.SH", "中国平安", "CN", ("平安",)),
    StockRecord("600036.SH", "招商银行", "CN", ("招行",)),
    StockRecord("000001.SZ", "平安银行", "CN", ()),
    StockRecord("000333.SZ", "美的集团", "CN", ("美的",)),
    StockRecord("002594.SZ", "比亚迪", "CN", ("BYD",)),
    StockRecord("300750.SZ", "宁德时代", "CN", ("宁德", "CATL")),
    StockRecord("688981.SH", "中芯国际", "CN", ("SMIC",)),
    StockRecord("601398.SH", "工商银行", "CN", ("工行",)),
    StockRecord("601288.SH", "农业银行", "CN", ("农行",)),
    # HK.
    StockRecord("00700.HK", "腾讯控股", "HK", ("腾讯", "Tencent")),
    StockRecord("09988.HK", "阿里巴巴", "HK", ("阿里", "Alibaba")),
    StockRecord("03690.HK", "美团", "HK", ("Meituan",)),
    StockRecord("01810.HK", "小米集团", "HK", ("小米", "Xiaomi")),
    StockRecord("00941.HK", "中国移动", "HK", ("中移动",)),
    StockRecord("02318.HK", "中国平安", "HK", ("平安",)),
    StockRecord("01299.HK", "友邦保险", "HK", ("友邦", "AIA")),
    # US.
    StockRecord("AAPL.US", "Apple", "US", ("苹果", "Apple Inc")),
    StockRecord("MSFT.US", "Microsoft", "US", ("微软",)),
    StockRecord("NVDA.US", "Nvidia", "US", ("英伟达", "NVIDIA")),
    StockRecord("TSLA.US", "Tesla", "US", ("特斯拉",)),
    StockRecord("AMZN.US", "Amazon", "US", ("亚马逊",)),
    StockRecord("GOOGL.US", "Alphabet", "US", ("谷歌", "Google")),
    StockRecord("META.US", "Meta", "US", ("Facebook",)),
    StockRecord("BABA.US", "Alibaba", "US", ("阿里巴巴", "阿里")),
    StockRecord("PDD.US", "PDD Holdings", "US", ("拼多多",)),
    StockRecord("NIO.US", "NIO", "US", ("蔚来",)),
    StockRecord("XPEV.US", "XPeng", "US", ("小鹏汽车", "小鹏")),
    StockRecord("LI.US", "Li Auto", "US", ("理想汽车", "Li Auto")),
)

CN_CODE_RE = re.compile(r"(?<!\d)(?:60\d{4}|68\d{4}|00\d{4}|30\d{4})(?!\d)")
HK_CODE_RE = re.compile(r"(?<!\d)(?:0?\d{4,5})\s*(?:\.HK|HK|港股)?(?!\d)", re.IGNORECASE)
US_TICKER_RE = re.compile(r"(?:\$|\bNASDAQ:|\bNYSE:|\bAMEX:|\bUS:)?\s*\b([A-Z]{1,5})\b(?:\.US)?")

STOP_US_WORDS = {
    "A", "AN", "THE", "AND", "OR", "OF", "TO", "IN", "ON", "FOR", "WITH", "BY", "CEO", "CFO",
    "IPO", "GDP", "CPI", "PPI", "PMI", "ETF", "SEC", "AI", "US", "USA", "HK", "CN", "RSS", "API",
}


def _norm_symbol(symbol: str, market: str | None = None) -> str:
    s = symbol.strip().upper().replace(" ", "")
    if s.endswith(".SH") or s.endswith(".SZ") or s.endswith(".HK") or s.endswith(".US"):
        return s
    if market == "CN":
        if s.startswith(("60", "68")):
            return f"{s}.SH"
        return f"{s}.SZ"
    if market == "HK":
        digits = re.sub(r"\D", "", s)
        if digits:
            return f"{digits.zfill(5)}.HK"
    if market == "US":
        return f"{s}.US"
    return s


def load_stock_universe(path: str | Path = "data/stocks.csv") -> list[StockRecord]:
    p = Path(path)
    records = list(DEFAULT_STOCKS)
    if not p.exists():
        return records

    with p.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            symbol = (row.get("symbol") or row.get("code") or "").strip()
            name = (row.get("name") or row.get("company_name") or "").strip()
            market = (row.get("market") or "").strip().upper()
            aliases_raw = row.get("aliases") or row.get("alias") or ""
            aliases = tuple(a.strip() for a in re.split(r"[|,，;；]", aliases_raw) if a.strip())
            if symbol and name and market:
                records.append(StockRecord(_norm_symbol(symbol, market), name, market, aliases))
    # 去重，用户 CSV 优先覆盖默认同 symbol。
    by_symbol: dict[str, StockRecord] = {}
    for r in records:
        by_symbol[r.symbol] = r
    return list(by_symbol.values())


def write_default_stock_universe(path: str | Path = "data/stocks.csv") -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        return
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["symbol", "name", "market", "aliases"])
        for r in DEFAULT_STOCKS:
            writer.writerow([r.symbol, r.name, r.market, "|".join(r.aliases)])


def _text(event: Event) -> str:
    # 只使用标题/摘要/正文做个股匹配，避免 URL、新闻 ID、页面编号里的数字误判成股票代码。
    return f"{event.title} {event.summary} {event.content}"


def _add_match(matches: dict[str, StockRecord], record: StockRecord) -> None:
    matches[record.symbol] = record


def match_stocks(event: Event, universe: Iterable[StockRecord]) -> list[StockRecord]:
    text = _text(event)
    lower_text = text.lower()
    matches: dict[str, StockRecord] = {}
    by_symbol = {r.symbol: r for r in universe}

    # CN 6 digit code detection. Require explicit stock-market context to reduce false positives from dates/news IDs.
    cn_context = any(token in text for token in ("A股", "股票", "证券", "上交所", "深交所", "北交所", "上市公司", ".SH", ".SZ", "股价", "涨停", "跌停", "公告"))
    if cn_context:
        for code in CN_CODE_RE.findall(text):
            symbol = _norm_symbol(code, "CN")
            if symbol in by_symbol:
                _add_match(matches, by_symbol[symbol])
            else:
                market = "CN"
                _add_match(matches, StockRecord(symbol, symbol, market, ()))

    # HK code detection, only when there are explicit HK markers or common HK terms nearby.
    hk_context = any(token in text for token in ("港股", "港交所", "联交所", ".HK", "HK"))
    if hk_context:
        for raw in HK_CODE_RE.findall(text):
            digits = re.sub(r"\D", "", raw)
            if len(digits) in {4, 5}:
                symbol = _norm_symbol(digits, "HK")
                if symbol in by_symbol:
                    _add_match(matches, by_symbol[symbol])
                elif digits != "00000":
                    _add_match(matches, StockRecord(symbol, symbol, "HK", ()))

    # US tickers: require $ / exchange marker / known ticker from universe to reduce false positives.
    for ticker in US_TICKER_RE.findall(text):
        if ticker in STOP_US_WORDS:
            continue
        symbol = _norm_symbol(ticker, "US")
        if symbol in by_symbol:
            marker_hit = f"${ticker}" in text or f"NASDAQ:{ticker}" in text or f"NYSE:{ticker}" in text or f"{ticker}.US" in text
            known_name_hit = any(alias.lower() in lower_text for alias in by_symbol[symbol].aliases) or by_symbol[symbol].name.lower() in lower_text
            if marker_hit or known_name_hit:
                _add_match(matches, by_symbol[symbol])

    # Name / alias matching. Chinese names are strong; English aliases require >=3 chars.
    for record in universe:
        candidates = (record.name, *record.aliases)
        for candidate in candidates:
            c = candidate.strip()
            if not c:
                continue
            if re.search(r"[\u4e00-\u9fff]", c):
                if c in text:
                    _add_match(matches, record)
                    break
            elif len(c) >= 3:
                # English aliases use word boundaries; avoids matching short generic fragments.
                if re.search(r"(?<![A-Za-z0-9])" + re.escape(c.lower()) + r"(?![A-Za-z0-9])", lower_text):
                    _add_match(matches, record)
                    break

    return list(matches.values())


def enrich_event_with_stocks(event: Event, universe: Iterable[StockRecord]) -> Event:
    matched = match_stocks(event, universe)
    if not matched:
        return event

    event.stock_symbols = [r.symbol for r in matched]
    event.stock_names = [r.name for r in matched]
    event.company_names = list(dict.fromkeys([r.name for r in matched]))
    event.markets = list(dict.fromkeys([r.market for r in matched]))
    event.is_individual_stock = True

    previous_primary = event.event_type
    if previous_primary != "individual_stock":
        event.secondary_event_types = list(dict.fromkeys([previous_primary, *event.secondary_event_types]))
    event.event_type = "individual_stock"
    event.event_tags = list(dict.fromkeys([*event.event_tags, *event.stock_symbols, *event.stock_names, "个股"]))
    event.frontend_tags = list(dict.fromkeys([*event.frontend_tags, "个股", *event.markets, *event.stock_symbols]))
    event.importance_score = max(event.importance_score, 3)
    event.classification_reason = (event.classification_reason + "; " if event.classification_reason else "") + "命中股票名称/代码，归入 individual_stock"
    event.raw.setdefault("stock_match", {})
    event.raw["stock_match"] = {
        "matched": [r.__dict__ for r in matched],
        "symbols": event.stock_symbols,
        "markets": event.markets,
    }
    return event


def enrich_events_with_stocks(events: list[Event], stock_csv_path: str | Path = "data/stocks.csv") -> list[Event]:
    write_default_stock_universe(stock_csv_path)
    universe = load_stock_universe(stock_csv_path)
    return [enrich_event_with_stocks(event, universe) for event in events]
