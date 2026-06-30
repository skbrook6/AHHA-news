# AHHA News Pusher v10.4

一个面向金融、宏观、政策与上市公司事件的实时新闻采集、分类、LLM 校验、资产影响判断、推送与本地 Dashboard 系统。

当前推荐形态：

```text
新闻/公告源 → Python 采集 → 规则分类与用户关注主题加分 → LLM 校验与资产影响判断 → SQLite 入库 → ntfy 即时提醒 → 本地 Dashboard 搜索/筛选/问答
```

---

## 1. 当前版本核心功能

v10.4 包含：

- 多种 source type：`rss`、`webpage_list`、`json_api`、`cninfo_announcements`
- 官方/一手信息源接入：央行、交易所、CNINFO、参考消息等，可继续在 `APIs.yaml` 中扩展
- 按日期保存运行文件：原始事件、过滤事件、发送队列、source health、push results 等
- 本地 SQLite 数据库：`data/events.db`
- 本地 Dashboard：搜索、filter、新闻回看、选中新闻后与 LLM 对话
- ntfy app 推送：用于手机即时提醒
- LLM 推送前校验：分类、importance、是否个股、资产影响、利多/利空判断
- 独立 prompt 文件：不用改 Python 就能调 LLM 判断逻辑
- 独立阶段性关注主题配置：例如世界杯、高考、台风、GTC 等，可临时提高打分

---

## 2. 项目结构

```text
china_news_pusher/
├── main.py                         # 采集主程序
├── api_server.py                   # Dashboard/API 服务
├── APIs.yaml                       # 总配置：信息源、runtime、LLM、push
├── requirements.txt
├── models.py
├── storage.py                      # JSONL/每日运行文件
├── storage_db.py                   # SQLite 入库与查询
├── utils.py
│
├── configs/
│   └── importance_boosts.yaml      # 阶段性关注主题加分配置
│
├── prompts/
│   ├── event_analysis_zh.txt       # 推送前逐条新闻分析 prompt
│   └── chat_with_events_zh.txt     # Dashboard 勾选新闻问答 prompt
│
├── pull_events/
│   ├── dispatcher.py
│   ├── rss_source.py
│   ├── webpage_list_source.py
│   ├── json_api_source.py
│   ├── cninfo_announcements_source.py
│   ├── article_date.py
│   └── http_utils.py
│
├── process_events/
│   ├── classify.py                 # 基础规则分类和 importance 初始打分
│   ├── stock_matcher.py            # 个股识别
│   ├── importance_boost.py         # 用户关注主题加分
│   ├── filter.py                   # 时间/分数过滤
│   ├── llm_client.py               # Ollama / OpenAI-compatible 调用
│   ├── llm_analyzer.py             # LLM 分析编排
│   ├── formatter.py                # 推送文本格式
│   └── deduplicate.py
│
├── push/
│   ├── dispatcher.py
│   ├── app_push.py                 # ntfy/Bark/PushPlus
│   ├── email_push.py
│   ├── webhook.py
│   └── console.py
│
├── static/
│   └── dashboard.html              # 本地 Dashboard 页面
│
├── data/                           # 本地数据，不建议提交 GitHub
└── logs/                           # 日志，不建议提交 GitHub
```

---

## 3. 安装依赖

建议使用项目虚拟环境，避免污染全局 Python。

### Windows PowerShell

```powershell
cd E:\liqing\china_news_pusher
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

如果你不想用虚拟环境，也可以直接：

```powershell
python -m pip install -r requirements.txt
```

---

## 4. 运行采集服务

在 VS Code 中打开整个项目文件夹，然后运行：

```powershell
python main.py
```

运行后会按当前日期生成文件，例如：

```text
data/raw_events_YYYYMMDD.jsonl
data/temp_events_YYYYMMDD.jsonl
data/merged_events_YYYYMMDD.jsonl
data/filtered_events_YYYYMMDD.jsonl
data/send_queue_YYYYMMDD.jsonl
data/source_health_YYYYMMDD.jsonl
data/push_results_YYYYMMDD.jsonl
data/run_summary_YYYYMMDD.jsonl
data/events.db
```

其中：

- `raw_events_YYYYMMDD.jsonl`：原始拉取结果
- `filtered_events_YYYYMMDD.jsonl`：被过滤掉的事件及原因
- `send_queue_YYYYMMDD.jsonl`：最终进入推送/入库队列的事件
- `source_health_YYYYMMDD.jsonl`：每个 source 是否正常、是否停更、是否缺时间
- `push_results_YYYYMMDD.jsonl`：每轮推送结果
- `events.db`：Dashboard 使用的数据库

---

## 5. 启动 Dashboard

另开一个 VS Code Terminal，保持 `main.py` 采集程序运行或先运行过一次采集。

```powershell
python -m uvicorn api_server:app --reload --host 127.0.0.1 --port 8000
```

打开：

```text
http://127.0.0.1:8000/dashboard
```

API 文档：

```text
http://127.0.0.1:8000/docs
```

Dashboard 支持：

- 按关键词搜索
- 按 importance 最低分/最高分过滤
- 按 source 过滤
- 按事件类型过滤
- 按 tag 过滤
- 按日期范围过滤
- 勾选新闻后向 LLM 提问

---

## 6. LLM 配置总览

LLM 配置在 `APIs.yaml`：

```yaml
runtime:
  llm:
    enabled: true
    provider: "ollama"        # ollama / openai_compatible
    base_url: "http://localhost:11434"
    model: "llama3.1:8b"
    timeout_seconds: 300
    temperature: 0.0
    max_events_per_round: 20
    min_rule_importance_for_llm: 1
    require_ok_for_push: true
    event_analysis_prompt: "prompts/event_analysis_zh.txt"
    chat_prompt: "prompts/chat_with_events_zh.txt"

  importance_boosts_path: "configs/importance_boosts.yaml"
```

字段含义：

- `enabled`: 是否启用 LLM
- `provider`: `ollama` 或 `openai_compatible`
- `base_url`: 模型服务地址
- `model`: 模型名
- `timeout_seconds`: 单次 LLM 请求最长等待时间
- `temperature`: 建议保持 `0.0`，方便输出稳定 JSON
- `max_events_per_round`: 每轮最多分析多少条
- `min_rule_importance_for_llm`: 规则分低于该值的新闻不送 LLM
- `require_ok_for_push`: true 时，LLM 校验失败的新闻不会推送
- `event_analysis_prompt`: 推送前新闻分析 prompt
- `chat_prompt`: Dashboard 勾选新闻问答 prompt

---

## 7. 使用本地 Ollama 模型

适合你本地有 GPU、模型运行速度稳定的情况。

### 7.1 确认 Ollama 正在运行

```powershell
ollama list
```

如果能看到模型列表，说明 Ollama 可用。

### 7.2 示例配置

```yaml
runtime:
  llm:
    enabled: true
    provider: "ollama"
    base_url: "http://localhost:11434"
    model: "qwen2.5:7b-instruct"   # 改成 ollama list 里真实存在的模型名
    timeout_seconds: 300
    temperature: 0.0
    max_events_per_round: 5
    min_rule_importance_for_llm: 2
    require_ok_for_push: false
    event_analysis_prompt: "prompts/event_analysis_zh.txt"
    chat_prompt: "prompts/chat_with_events_zh.txt"

  importance_boosts_path: "configs/importance_boosts.yaml"
```

本地模型较慢时建议：

```yaml
max_events_per_round: 3
min_rule_importance_for_llm: 3
require_ok_for_push: false
```

等确认速度和质量后，再提高处理数量。

---

## 8. 通过 Ollama 使用 Cloud 模型

如果你希望仍然通过 Ollama 接口调用在线模型，可以使用 Ollama Cloud 模型。配置仍然是 `provider: "ollama"`，区别是 `model` 换成 cloud 模型名。

### 8.1 先登录 Ollama

```powershell
ollama signin
```

### 8.2 拉取或确认 cloud 模型

```powershell
ollama pull gpt-oss:20b-cloud
ollama list
```

### 8.3 YAML 示例

```yaml
runtime:
  llm:
    enabled: true
    provider: "ollama"
    base_url: "http://localhost:11434"
    model: "gpt-oss:20b-cloud"
    timeout_seconds: 300
    temperature: 0.0
    max_events_per_round: 50
    min_rule_importance_for_llm: 1
    require_ok_for_push: true
    event_analysis_prompt: "prompts/event_analysis_zh.txt"
    chat_prompt: "prompts/chat_with_events_zh.txt"

  importance_boosts_path: "configs/importance_boosts.yaml"
```

如果日志出现：

```text
LLMError("Empty Ollama response ...")
```

说明 Ollama 返回了空内容。可以尝试：

- 换一个 cloud 模型
- 降低 `max_events_per_round`
- 把 `require_ok_for_push` 临时改成 `false`
- 检查 prompt 是否要求严格 JSON 输出

---

## 9. 直接使用在线 OpenAI-compatible 模型

适合直接接 OpenAI、DeepSeek、通义千问兼容接口、OpenRouter 等。

### 9.1 设置环境变量

不要把 API key 写进 `APIs.yaml` 或提交到 GitHub。用环境变量。

Windows PowerShell 临时设置：

```powershell
$env:LLM_API_KEY="你的API_KEY"
```

永久设置可以用系统环境变量界面，或者：

```powershell
setx LLM_API_KEY "你的API_KEY"
```

重新打开 VS Code Terminal 后生效。

### 9.2 OpenAI-compatible YAML 示例

```yaml
runtime:
  llm:
    enabled: true
    provider: "openai_compatible"
    base_url: "https://api.openai.com"
    model: "gpt-4o-mini"
    api_key_env: "LLM_API_KEY"
    timeout_seconds: 120
    temperature: 0.0
    max_events_per_round: 50
    min_rule_importance_for_llm: 1
    require_ok_for_push: true
    event_analysis_prompt: "prompts/event_analysis_zh.txt"
    chat_prompt: "prompts/chat_with_events_zh.txt"

  importance_boosts_path: "configs/importance_boosts.yaml"
```

如果你的服务商要求 base URL 包含 `/v1`，而当前代码会自动拼接 `/v1/chat/completions`，则 `base_url` 通常应写成不带 `/v1` 的根地址，例如：

```yaml
base_url: "https://api.openai.com"
```

如果服务商文档要求特殊路径，可以根据实际返回错误再调整。

---

## 10. Prompt 文件怎么改

v10.2+ 已经把 prompt 拆到独立文件：

```text
prompts/event_analysis_zh.txt
prompts/chat_with_events_zh.txt
```

### `event_analysis_zh.txt`

用于推送前逐条新闻分析。主要负责：

- 修正规则分类
- 判断是否真的涉及个股
- 识别影响资产
- 判断利多/利空/中性/不确定
- 生成 `impact_summary`
- 输出严格 JSON

### `chat_with_events_zh.txt`

用于 Dashboard 中勾选新闻后的自由问答。

改完 prompt 后，重启 `main.py` 和 `api_server.py`。

---

## 11. 阶段性关注主题加分

v10.4 新增：

```text
configs/importance_boosts.yaml
```

`APIs.yaml` 中需要有：

```yaml
runtime:
  importance_boosts_path: "configs/importance_boosts.yaml"
```

示例：

```yaml
enabled: true

topics:
  - id: world_cup
    name: 世界杯
    enabled: true
    keywords:
      - 世界杯
      - 世预赛
      - FIFA
      - World Cup
    boost_score: 3
    min_score: 4
    max_score: 7
    tags:
      - 世界杯
      - 体育事件
    event_type_if_other: sports_event
    preserve_after_llm: true
    reason: 用户阶段性关注世界杯相关事件
    llm_guidance: 如果新闻与世界杯、FIFA、主办国、转播权、赞助商或足球赛事直接相关，可以提高评分；普通体育花边不要提高。
```

字段含义：

- `enabled`: 是否启用该主题
- `keywords`: 命中关键词
- `boost_score`: 命中后加几分
- `min_score`: 命中后至少多少分
- `max_score`: 命中后最高保底到多少分，防止无限提高
- `tags`: 命中后追加到事件标签
- `event_type_if_other`: 原本是 `other` 时可改成该类型
- `preserve_after_llm`: LLM 后仍保留该主题的保底分和标签
- `llm_guidance`: 注入 prompt，指导 LLM 对该主题加减分

适合临时关注：高考、世界杯、台风、AI 大会、某家公司、某行业会议等。

---

## 12. ntfy 推送配置

`APIs.yaml` 中：

```yaml
push:
  channels:
    - type: app
      enabled: true
      provider: ntfy
      server_url: "https://ntfy.sh"
      topic: "你的topic"
      min_importance_score: 2
      priority: "default"
      tags: ["newspaper", "cn"]
      max_body_chars: 1200
      delay_seconds: 0.2
```

手机安装 ntfy App，订阅相同 topic，即可收到推送。

如果中文标题推送报编码错，确认你使用的是 v6.1 之后的 `push/app_push.py`。

---

## 13. 信息源维护

所有信息源在 `APIs.yaml` 的 `sources:` 下管理。

常见字段：

```yaml
- id: pbc_open_market
  name: 中国人民银行-公开市场业务
  source_type: webpage_list
  enabled: true
  url: "https://..."
  default_event_type: "monetary_policy"
  country: "CN"
  language: "zh-CN"
```

运行后重点看：

```text
data/source_health_YYYYMMDD.jsonl
```

常见状态：

- `ok`: 正常
- `empty`: 没抓到内容
- `no_valid_time`: 抓到内容但没有发布时间
- `stale`: 最新新闻太旧
- `error`: 请求或解析失败

如果某个 source 长期 `empty / error / stale / no_valid_time`，在 `APIs.yaml` 中改：

```yaml
enabled: false
```

---

## 14. GitHub 上传前必须注意

不要提交这些内容：

```text
data/
logs/
.venv/
__pycache__/
*.db
*.jsonl
*.log
.env
```

不要把 API key、邮箱密码、客户邮箱、ntfy 私密 topic 写进公开仓库。

建议提交：

```text
main.py
api_server.py
APIs.yaml 或 APIs.example.yaml
requirements.txt
README.md
configs/importance_boosts.yaml
prompts/*.txt
pull_events/
process_events/
push/
static/
```

如果 `APIs.yaml` 里有私人 topic、邮箱、API key，建议复制一份：

```text
APIs.example.yaml
```

然后把敏感内容清空，只提交 example。

---

## 15. 推荐 `.gitignore`

在项目根目录创建 `.gitignore`：

```gitignore
# Python
__pycache__/
*.py[cod]
*.pyo
*.pyd
.Python
.venv/
venv/
env/

# Local data and logs
data/
logs/
*.db
*.sqlite
*.sqlite3
*.jsonl
*.log

# Secrets
.env
*.env
secrets.yaml
secrets.yml

# IDE
.vscode/
.idea/

# OS
.DS_Store
Thumbs.db
```

如果你想保留 VS Code 配置，也可以删掉 `.vscode/` 这一行。

---

## 16. 上传到 GitHub：命令行方式

### 16.1 初始化 Git 仓库

在项目根目录：

```powershell
git init
git status
```

### 16.2 添加 `.gitignore`

确认 `.gitignore` 已经创建，然后检查哪些文件会被提交：

```powershell
git status
```

如果看到 `data/`、`logs/`、`.venv/` 还在待提交列表，说明 `.gitignore` 没写对或这些文件已经被 Git 跟踪了。

### 16.3 首次提交

```powershell
git add .
git commit -m "Initial AHHA News Pusher"
```

### 16.4 在 GitHub 创建空仓库

在 GitHub 新建 repository，建议先不要勾选自动生成 README，因为本地已经有 README。

假设你的仓库地址是：

```text
https://github.com/你的用户名/ahha-news-pusher.git
```

执行：

```powershell
git branch -M main
git remote add origin https://github.com/你的用户名/ahha-news-pusher.git
git push -u origin main
```

---

## 17. 上传到 GitHub：VS Code 图形界面方式

1. VS Code 打开项目文件夹
2. 左侧点 Source Control 图标
3. 如果提示 Initialize Repository，点击初始化
4. 确认 `.gitignore` 已经排除了 `data/`、`logs/`、`.venv/`
5. 输入 commit message，例如 `Initial AHHA News Pusher`
6. 点击 Commit
7. 点击 Publish Branch
8. 选择 GitHub，并按提示授权
9. 选择 public 或 private repository

如果项目里含有真实客户邮箱、API key、ntfy 私密 topic，建议选择 private，或者先清理敏感配置再公开。

---

## 18. 后续开发建议

建议 Git 分支习惯：

```powershell
git checkout -b feature/new-source-safe
git add .
git commit -m "Add SAFE source improvements"
git push -u origin feature/new-source-safe
```

稳定后再合并到 `main`。

建议版本命名：

```text
v10.4  当前：importance boosts + prompt 外置 + LLM 推送前校验
v10.5  下一步：更稳定的官方源、LLM fallback、dashboard 改进
v11    后端部署/远程访问/多用户订阅
```
