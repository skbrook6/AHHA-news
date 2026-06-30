# AHHA News App / API Roadmap

## 目标架构

当前 Python 程序继续作为后端数据采集服务：

1. `main.py` 按轮次拉取信息源。
2. 本地处理：去重、分类、个股识别、过滤。
3. 写入：JSONL 日志 + `data/events.db` SQLite 数据库。
4. `api_server.py` 对前端提供 REST API。
5. 移动端 App 只负责登录、筛选、搜索、浏览、接收推送。

后续商业化版本建议拆成：

- collector service：新闻采集和处理。
- API service：用户、权限、搜索、订阅、筛选条件。
- push service：APNs / FCM 定向推送。
- frontend：Flutter / React Native / Swift / Kotlin。

## 当前 v8 已提供的 API

启动：

```bash
uvicorn api_server:app --reload --host 127.0.0.1 --port 8000
```

接口：

- `GET /health`
- `GET /events`
- `GET /events/{event_id}`
- `GET /filters`
- `GET /stocks/search?q=腾讯`

示例：

```text
/events?event_type=individual_stock&market=CN&min_importance=3&limit=50
/events?q=央行&min_importance=3
/events?stock_symbol=00700.HK
/stocks/search?q=英伟达
```

## 前端筛选建议

移动端首页建议提供以下 filter：

- 时间：今日 / 3日 / 7日 / 自定义。
- 类型：个股、货币政策、监管、宏观数据、地缘政治、商品、科技产业。
- 市场：CN / HK / US。
- 重要性：>=2 / >=3 / >=5。
- 来源：PBC、CNINFO、中国新闻网等。
- 关键词：全文搜索。
- 个股：代码或公司名搜索。

## 个股识别逻辑

`process_events/stock_matcher.py` 会加载 `data/stocks.csv`。

CSV 字段：

```csv
symbol,name,market,aliases
00700.HK,腾讯控股,HK,腾讯|Tencent
AAPL.US,Apple,US,苹果|Apple Inc
600519.SH,贵州茅台,CN,茅台
```

命中股票代码、公司名或别名后，事件会被归类为：

```text
individual_stock
```

并附加字段：

- `is_individual_stock`
- `markets`
- `stock_symbols`
- `stock_names`
- `company_names`
- `frontend_tags`

## 推送商业化建议

ntfy 适合早期测试。正式 App 建议：

- iOS：APNs。
- Android：Firebase Cloud Messaging。
- 后端保存用户筛选条件。
- 每条事件入库后，根据用户订阅条件匹配后再定向推送。

用户订阅条件示例：

```json
{
  "user_id": "u_001",
  "min_importance": 3,
  "event_types": ["individual_stock", "monetary_policy", "regulation"],
  "markets": ["CN", "HK", "US"],
  "stock_symbols": ["00700.HK", "NVDA.US", "600519.SH"],
  "keywords": ["央行", "制裁", "问询函"]
}
```
