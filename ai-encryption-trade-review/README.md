# AI Trade Review

一个面向 Claude Code 的交易复盘 Skill，支持加密资产、股票/ETF 及其代币化标的。默认从 `trading-monitor` 拉取固定的 Skill 复盘批次和 14 列原始导出，再获取已落 MySQL 的历史 K 线、EMA/形态指标和事件窗口证据；Claude Code 先识别实际资产身份并复用批次级 WebSearch 研究，再基于精简证据摘要完成决策评价与 Markdown 报告，最后逐笔回写 AI 结果、失败原因和批次总结。仍保留 CSV/XLSX 手动导入流程。

## 1. 环境、权限与架构

- Python 3.10+
- 可访问 `trading-monitor`，默认 `http://127.0.0.1:8089`
- 服务端已提供 `/skill/review-batches/**` 接口，并执行行情相关 `sql/market_kline.sql`
- Claude Code（用于 Skill 工作流和 WebSearch）

Token 权限已从仅读取行情扩大为：

- `/market/**`：K 线与交易上下文读取；
- `/skill/review-batches/**`：复盘批次创建/查询、review 分页、AI 报告回写、失败回写和总结回写。

```text
POST /skill/review-batches（或 --resume-batch）
  -> 拉取全部 review 分页 + 原样保存 14 列 trades.csv
  -> parse_trades.py
  -> fetch_klines.py -> /market/trade-context -> MySQL/必要的 Binance 缺口回源
  -> generate_report.py -> evidence/<trade_id>.json + evidence/digests/<trade_id>.md
  -> research_plan.py -> 共享 market/asset 研究任务与资产身份 profile
  -> Claude Code 按任务复用 WebSearch + 基于 digest 写 reports/<trade_id>.md
  -> batch_status.py -> status.md + report_conclusions.md -> summary.md
  -> review_batch.py publish / failure / summary 回写
```

Token 只从进程环境变量或 Skill 根目录的 gitignored `.env` 读取，不写入 `config.yaml`、命令行参数、日志、异常、报告或 `batch.json`。进程中已设置的环境变量优先于 `.env`。

```bash
export TRADING_MONITOR_BASE_URL=http://127.0.0.1:8089
export TRADING_MONITOR_API_TOKEN='<same-token-as-server>'
```

也可以把 `TRADING_MONITOR_API_TOKEN` 放在 Skill 根目录 `.env`；需要访问 API 的脚本会通过 `market_api.load_local_env()` 自动加载。不要把真实 token 提交到仓库。

安装依赖：

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 2. 服务端复盘批次 API

统一响应信封为：

```json
{"code": 0, "message": "ok", "data": {}}
```

`code` 非 0 按业务失败处理；HTTP 401/403 明确提示检查 token 和权限；429、5xx 和连接错误使用有限退避重试，其他 4xx（包括 409 筛选冲突）不盲目重试。错误信息包含 URL 和 HTTP 状态，并在输出前移除已配置 token。

使用的接口：

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/skill/review-batches` | 按 `runKey` 和筛选创建/幂等恢复批次 |
| GET | `/skill/review-batches/{batchId}` | 查询批次 |
| GET | `/skill/review-batches/{batchId}/reviews?page=1&size=50` | 分页拉取固定批次 |
| PUT | `/skill/review-batches/{batchId}/reviews/{reviewId}/ai` | 回写 Markdown、证据和版本 |
| POST | `/skill/review-batches/{batchId}/reviews/{reviewId}/failure` | 回写安全且截断后的失败原因 |
| PUT | `/skill/review-batches/{batchId}/summary` | 回写批次总结 |

请求和响应使用 camelCase，ID 按字符串处理。`prepare` 的创建请求包含：

```text
runKey, accountId, symbol, direction,
openedStartTime, openedEndTime, closedStartTime, closedEndTime, limit
```

同 `runKey` + 同筛选可幂等恢复；不同筛选由后端判定冲突。此时恢复原筛选、使用 `--resume-batch`，或明确使用 `--new-run`，不要悄悄更换批次条件。

## 3. 14 列导入格式

手动模式支持 `.csv`、`.xlsx`、`.xls`。标准导出为以下 14 列，表头和顺序与“个人仓位 -> 成交历史”一致：

```text
主键ID, 账户, 平台, 币种, 方向, 开仓时间, 平仓时间,
开仓均价, 平仓均价, 最大持仓量, 已平仓数量,
已实现盈亏, ROI, 杠杆
```

也兼容常见英文/中文别名：

| 标准字段 | 可识别列名示例 |
|---|---|
| trade_id | 主键ID、position_round_id、交易ID、订单ID |
| account | 账户、账号 |
| platform | 平台、交易所 |
| symbol | 币种、交易对 |
| side | 方向、持仓方向 |
| open_time / close_time | 开仓/平仓时间、entry_time/exit_time |
| entry_price / exit_price | 开仓/平仓均价、open_price/close_price |
| max_qty / closed_qty | 最大持仓量、已平仓数量 |
| realized_pnl | 已实现盈亏、pnl |
| roi / leverage | ROI、收益率；杠杆 |

- `主键ID` 是仓位回合 ID。服务端批次直接把 `exportValues` 写入 CSV，不格式化长 ID、ROI 或时间。
- CSV 解析以字符串读取，避免超过 JavaScript/Excel 安全整数范围的主键被 pandas 或科学计数法破坏；数值字段随后由 `normalize_trades` 显式解析。
- 手动文件缺少主键时会根据文件名、行号等生成稳定 ID；重复 ID 会追加行号后缀。服务端批次要求主键非空且唯一，并保存 `reviewId ↔ trade_id` 映射。
- 单行时间、价格或方向错误只标记当前行，不中断整个文件。
- 时间默认按 `Asia/Shanghai` 解释；其他时区使用 `--timezone`。带时区的 ISO 时间会保留并转换为 UTC。
- 方向支持做多/多/long/buy，以及做空/空/short/sell。
- 平台标准化为 `BINANCE`、`OKEX` 等，原始显示值保存在 `platform_display`。
- `5%` 解析为 `roi=5`、`roi_unit=percent`，不要再乘 100 或除以 100。没有 `%` 的裸数值无法确认是比率还是百分点，标记为 `roi_unit=unknown`，脚本不擅自换算。

每行视为一个已完成的仓位回合，可能包含多次加仓/减仓；不要把它当成单笔成交。

## 4. 默认完整流程

### 4.1 对话收集范围并创建或恢复批次

新批次不需要每次手动修改 `config.yaml`。Skill 会通过对话收集范围，并用 `--scope-json` 传给 `prepare`：

- `time_range` 必填：必须提供带时区的 `start`/`end`，或由用户明确选择 `all_history: true`；
- `field` 默认 `closed`，也支持 `opened`；
- `account_id`、`symbol`、`direction`、`limit` 可选，省略或为 `null` 表示全部/不限；
- 时间信息缺失、只有单边边界、时区缺失或起止倒置时，脚本拒绝创建批次，Skill 必须继续询问用户，不能擅自按全部历史处理。

```bash
python scripts/review_batch.py prepare --config config.yaml --scope-json '{
  "time_range": {
    "field": "closed",
    "start": "2026-11-30T00:00:00+08:00",
    "end": "2026-12-06T23:59:59+08:00"
  },
  "account_id": null,
  "symbol": null,
  "direction": null,
  "limit": null
}'
```

明确复盘全部历史：

```bash
python scripts/review_batch.py prepare --config config.yaml \
  --scope-json '{"time_range":{"all_history":true}}'
```

成功后会打印批次目录、总数和可直接复制的后续命令。本地目录为：

```text
data/output/batches/<batchId>/
├── batch.json
├── trades.csv
├── trades.normalized.csv   # parse_trades.py 后生成
├── cache/                  # manifest checkpoint + market JSON
├── evidence/
│   ├── <trade_id>.json     # 完整证据，供本地 AI/digest/下钻；上传时生成紧凑副本
│   └── digests/<trade_id>.md
├── research/
│   ├── plan.json / plan.md
│   ├── assets/<SYMBOL>.md
│   └── tasks/<task_id>.md
├── reports/
├── status.json / status.md
├── report_conclusions.md
└── summary.md
```

`batch.json` 保存：

- `runKey` 和服务端 `batch`；
- `pagination.total/pageSize/pages/fetched/complete`；
- `items[]` 中的 `reviewId`、`trade_id`、`exportPrimaryKey`、状态和回写时间。

创建请求已发出但分页未完成时，`data/output/batches/pending-run.json` 会保留非敏感 runKey 和筛选。再次 `prepare` 且不传新的 `--scope-json` 时，会直接复用 pending 中保存的筛选，无需重新回答时间范围；此时 `config.yaml` 里的旧静态筛选不会覆盖 pending。如果显式传入新范围，则必须与 pending 一致。已知批次 ID 后可恢复：

```bash
python scripts/review_batch.py prepare --resume-batch <batchId>
```

如果本地 `batch.json` 存在，恢复时优先使用其中的 runKey、batch 和映射，不再 POST 创建或 GET 批次详情，而是重新逐页拉取完整 review 列表。`--resume-batch` 用于恢复固定批次，不需要重新提供时间范围。`--new-run` 仅用于明确放弃未完成的 pending runKey，并需要新的已确认时间范围（通常通过 `--scope-json` 传入）。

### 4.2 解析、拉行情、生成证据与研究计划

使用 `prepare` 打印的实际路径，或替换下面的 `<batchId>`：

```bash
python scripts/parse_trades.py \
  --input data/output/batches/<batchId>/trades.csv \
  --output data/output/batches/<batchId>/trades.normalized.csv \
  --timezone Asia/Shanghai

python scripts/fetch_klines.py \
  --trades data/output/batches/<batchId>/trades.normalized.csv \
  --config config.yaml \
  --output-dir data/output/batches/<batchId>/cache

python scripts/generate_report.py \
  --trades data/output/batches/<batchId>/trades.normalized.csv \
  --cache-dir data/output/batches/<batchId>/cache \
  --output-dir data/output/batches/<batchId>/evidence

python scripts/research_plan.py \
  --trades data/output/batches/<batchId>/trades.normalized.csv \
  --config config.yaml \
  --output-dir data/output/batches/<batchId>/research
```

行情缓存只有在请求参数一致、缓存结构版本一致、响应 SHA-256 校验通过且 post-exit/高周期收尾窗口完整时才复用。最近平仓、配置变化、缓存结构升级、文件被修改或上次未完成的交易会重新请求；中断后重跑同一命令即可从 manifest checkpoint 继续。当前 v3 会重新获取缺少每笔交易精确 `queryRange` 的 v2 缓存；v2 曾补充开平仓事件所在 K 线。需要强制绕过本地缓存时，为 `fetch_klines.py` 加 `--refresh`。行情请求存在 `error` 时命令返回非零；`validation_failed` 是交易行校验失败，不与网络错误混为一谈。

`generate_report.py` 同时生成完整 evidence 和 `evidence/digests/<trade_id>.md`。写报告时先读 digest；它保留全部数据质量警告、开平仓快照、近期 K 线、持仓极值和省略数量，但不会把数百 KB 的完整 JSON 送入模型。需要查看被省略的窗口时：

```bash
python scripts/evidence_digest.py \
  --evidence data/output/batches/<batchId>/evidence/<trade_id>.json \
  --interval 15m --window during --last 30

python scripts/evidence_digest.py \
  --evidence data/output/batches/<batchId>/evidence/<trade_id>.json \
  --interval 15m --window preEntry --all
```

`--window` 支持 `preEntry`、`during`、`postExit`、`entrySnapshot`、`exitSnapshot`；`--all` 输出该窗口全部 K 线，`--last N` 只看最后 N 根。本地完整 JSON 不会被裁剪，继续供 AI 分析、digest、审计和下钻使用；`publish` 只上传由它生成的紧凑副本，不上传完整 OHLC 窗口。

研究计划按配置时区的日期生成共享的 `market:<date>` 与 `asset:<SYMBOL>:<date>` 任务，并保留每笔交易自己的开平仓 cutoff。先为每个 symbol 建立/复用 `research/assets/<SYMBOL>.md`，确认它是加密资产、股票、ETF、代币化股票/ETF 还是 `unknown`。同一任务只搜索一轮，结果写入 `research/tasks/<task_id>.md`；完成后在 frontmatter 标记 `status: complete`，重跑计划即可显示可复用状态。

随后按 `SKILL.md`、`prompts/trade_review.md`、`references/technical_rules.md`、`references/market_research.md` 和 `references/report_template.md` 逐笔生成：

```text
data/output/batches/<batchId>/reports/<trade_id>.md
```

共享的是带发布时间和 URL 的事实，不是结论。开仓信息只能使用该笔 `open_time` 前已公开的内容；持仓和平仓后信息不得向前追溯使用。股票/ETF 研究底层公司、财报、SEC/交易所文件、公司行动、ETF 机制和行业因素，不能套用代币解锁或链上漏洞；代币化产品还要区分底层市场与代币场所风险。

### 4.3 中断恢复与报告完成状态

恢复已有批次时先运行：

```bash
python scripts/batch_status.py --batch-id <batchId>
# 或：python scripts/batch_status.py --batch-dir data/output/batches/<batchId>
```

该命令读取 `batch.json`、报告、evidence 和行情 manifest，生成：

- `status.json`：完整机器可读计数、逐 ID 状态和 manifest 状态；
- `status.md`：`reports_ready`、报告缺失/为空、结论缺失/不完整、evidence 缺失和行情状态计数；
- `report_conclusions.md`：从每份报告的 `## 6. 复盘结论` 到下一同级标题之间的摘录，不包含信息来源和前文细节。

已有结论和 `### 置信度` 的报告视为 ready，恢复时不要重复生成；只补做缺失、为空、结论缺失或不完整的条目。用户明确要求重做时才重写。状态命令只写上述三个本地状态文件，不上传、不修改报告或 evidence。

### 4.4 逐笔回写 AI 报告

单笔发布：

```bash
python scripts/review_batch.py publish \
  --batch-id <batchId> \
  --trade-id <trade_id>
```

批量发布所有“本地报告已存在”的条目：

```bash
python scripts/review_batch.py publish --batch-id <batchId> --all
```

- `--all` 跳过尚未生成报告的条目；某一笔读取、证据校验或 HTTP 发布失败时继续处理其余条目，最终退出码为 1。
- 重复执行 PUT 是安全的，会重新上传当前报告和紧凑证据，便于修订后更新。
- 发布时先计算本地完整 evidence 文件的原始 SHA-256，再上传投影副本：保留 `trade`、`data_quality`、`queryRange`、警告、截断状态、未知字段和其他元数据；七类 K 线窗口替换为仅含数量与开闭时间的 `windowBoundaries`，并写入 `evidenceCompaction`。本地完整 JSON 保持逐字节不变，重复投影和发布结果确定且幂等。
- `evidence/<trade_id>.json` 必须是 JSON object，且 `evidence.trade.trade_id` 必须与导出主键及 `batch.json` 的 `trade_id` 完全一致；校验针对本地完整 evidence。
- 如存在多个本地批次，可显式传 `--batch-id`；也可用 `--batch-dir data/output/batches/<batchId>` 直接指定目录。只有一个本地批次时可省略批次参数。

### 4.5 回写失败

AI 无法完成某笔复盘时，不要编造报告：

```bash
python scripts/review_batch.py failure \
  --batch-id <batchId> \
  --trade-id <trade_id> \
  --message '缺少有效开平仓时间，未请求行情，无法评价决策'
```

`--message` 会移除已配置 token 并截断到最多 2000 个字符。HTTP 发布失败应与“复盘失败”区分：前者修复后重试 `publish`，不要误记为交易复盘失败。

### 4.6 回写批次总结

将总结写入：

```text
data/output/batches/<batchId>/summary.md
```

写总结前先运行 `batch_status.py`，阅读 `status.md` 和 `report_conclusions.md`。只有结论缺失/不完整或需要核对细节时才读对应完整报告，避免总结阶段再次加载所有全文。

总结必须覆盖批次中的**全部仓位**，包括失败、缺行情、平台不支持、数据校验失败和尚未完成的条目；不能只总结盈利单或成功报告。若胜率、盈亏等统计排除了某些记录，必须明确列出排除范围和原因。

```bash
python scripts/review_batch.py summary --batch-id <batchId>
```

空文件会被拒绝，不发送 HTTP 请求。

## 5. 手动 CSV/XLSX 兜底流程

没有服务端批次时，仍可使用原文件流程：

```bash
python scripts/parse_trades.py \
  --input data/input/trades.xlsx \
  --output data/output/trades.normalized.csv \
  --timezone Asia/Shanghai

python scripts/fetch_klines.py \
  --trades data/output/trades.normalized.csv \
  --config config.yaml \
  --output-dir data/cache

python scripts/generate_report.py \
  --trades data/output/trades.normalized.csv \
  --cache-dir data/cache \
  --output-dir data/output/evidence

python scripts/research_plan.py \
  --trades data/output/trades.normalized.csv \
  --config config.yaml \
  --output-dir data/output/research
```

手动报告放在 `data/output/reports/<trade_id>.md`，整体总结放在 `data/output/portfolio_summary.md`。模型起草时使用 `data/output/evidence/digests/<trade_id>.md`，需要细节时再按窗口下钻。没有 `batch.json` 时不存在 `reviewId` 映射，因此不能调用服务端 `publish`、`failure`、`summary` 或依赖 `batch.json` 的 `batch_status.py`。

## 6. K 线窗口、指标与无未来数据规则

- 15m：开仓前 500 根已收盘 K 线 + 持仓期间 + 平仓后 40 根。
- 30m/1h/4h：大级别背景；开仓判断只能使用开仓前已收盘 K 线。
- 服务端额外使用 200 根**请求周期**预热 K 线计算 EMA20/EMA120；高级别周期的预热会换算为对应数量的 15m 基础数据，EMA 仍在聚合后的目标周期序列上计算。
- `market_data` 按币种、周期嵌套；窗口字段为 `entrySnapshot`、`exitSnapshot`、`entryEventCandle`、`exitEventCandle`、`preEntry`、`during`、`postExit`、`totalDuringBars`、`duringTruncated`、`cacheStatus` 和 `warnings`。窗口内每根 K 线已按 `response.fields` 转成 `open_time`、`ema20` 等 snake_case 字段。`entryEventCandle`/`exitEventCandle` 是开平仓事件实际所在的 K 线，供审计和图表定位；可能包含事件后的价格行为，不进入 AI 无前视摘要，也不得当作事件发生时已知信息。
- 事件时刻尚未收盘的 K 线不能用于当时的 EMA/形态判断。`post_exit` 只能用于离场后的结果观察。
- EMA 和形态只由 trading-monitor 计算；本 Skill 不维护 `calculate_indicators.py`，避免两套口径漂移。
- 历史接口只返回已收盘 K 线；请求延伸到未收盘区间时会截断并给出警告。
- `evidence/digests/<trade_id>.md` 是模型入口，不是 evidence 替代品。摘要会显示 `omitted=N`；省略的 K 线仍完整保存在 JSON 中，通过 `evidence_digest.py` 指定窗口读取，不要为了查看局部走势整读整个文件。

### 行情缓存与断点

`cache/manifest.json` 记录每笔请求的 `requestHash`、响应 `responseSha256`、`fetchedAt`、`reused` 和状态，并在开始及每个 API 批次后原子更新。可复用条目必须同时满足：旧状态为 `ok`、交易请求和配置/options 的 hash 一致、响应文件 SHA-256 一致、交易已过 `closeTime + post_exit_15m + 最大高周期` 的完整收尾等待期。

`pending`、`error`、`validation_failed` 或 hash/ID/symbol 校验失败的响应不会被冒充为本次可用行情；`generate_report.py` 会把拒绝原因写入 `data_quality`。旧格式 manifest 缺少新 hash 时会安全地重新请求一次。需要全部强制刷新时使用 `fetch_klines.py --refresh`。

MySQL 中的 `market_kline` 以 `(platform, symbol, interval_code, open_time)` 唯一，时间列使用 UTC `datetime(3)`，不保存 bigint epoch millis；服务和行情接口仍统一使用 epoch millis，由 MyBatis TypeHandler 转换。新逻辑只写入/读取 `interval_code='15m'` 的基础 K 线；`market_kline_coverage` 也只记录 15m 成功同步区间。相同或重叠范围再次请求时，覆盖部分直接读库，只有缺口访问 Binance；先查 15m 后再查高级别可复用同一份基础数据。上市前/无成交的空区间也会被 coverage 记录，避免反复回源。

30m、1h、4h 由完整且时间桶对齐的 15m K 线聚合，OHLC 取首开/最高/最低/末收，成交量、成交笔数和主动买卖量求和。缺根或桶内空缺会跳过并产生 `INCOMPLETE_HIGHER_TIMEFRAME` 警告，不会把不完整区间冒充完整高级别 K 线。旧数据库记录保留但不参与新查询。指标不单独落库，而是每次由目标周期序列重算。

## 7. 平台与数据边界

- 当前 K 线适配器仅支持 Binance USD-M 永续合约。
- OKX 记录会保留并标记缺少行情，然后继续基于交易事实和公开新闻复盘；不得用 Binance 同币种行情替代。
- `benchmark_symbols` 默认为空，不再自动请求 BTCUSDT/ETHUSDT；需要额外基准时可在 YAML 配置。
- 行情接口的 `BINANCE`/`OKEX` 平台字段和 `*USDT` 名称不能证明底层资产类型。`SKHYNIXUSDT`、`SOXLUSDT`、`SPCXUSDT` 等必须先核实是股票、ETF 还是代币化产品；无法核实则保持 `unknown`，不得强行套用加密项目叙事。底层公司/基金事件、代币场所公告和交易时段分别记录。
- ROI 口径可能受保证金模式、仓位变化、手续费等影响；脚本不重新推导 ROI。
- 导出文件不含手续费、资金费和完整加减仓明细时，已实现盈亏可能不是净盈亏，也无法精确还原账户风险。
- 15m OHLCV 不能还原 K 线内部成交顺序，也不等同逐笔成交或精确 CVD。
- 公开新闻检索可能有覆盖缺口；“未检索到”不等于“没有消息”。

## 8. 配置

编辑 `config.yaml`：

- `review.time_range`：新批次的必填时间范围。通常保持 `null`，由 Skill 对话生成并通过 `--scope-json` 传入；只有明确设置为 `{all_history: true}` 或包含完整 `field/start/end` 时才有效。
- `review.account_id/symbol/direction/limit`：旧的静态默认筛选，通常保持 `null`；对话参数通过 `--scope-json` 覆盖它们。`limit=null` 表示由后端处理或不额外限制。
- `review.opened_start_time/opened_end_time/closed_start_time/closed_end_time`：兼容旧配置的静态时间边界；任一口径一旦设置，开始和结束必须成对提供、包含时区且起止顺序有效，否则脚本会拒绝执行。新流程优先使用 `time_range` / `--scope-json`。
- `review.page_size`：reviews 分页大小，默认 50，必须为正整数。
- `market_api.base_url`：也可用 `TRADING_MONITOR_BASE_URL` 覆盖，默认 `http://127.0.0.1:8089`。
- `market_api.klines_path/trade_context_path`：行情接口路径。
- `market_api.auth`：Token 请求头和环境变量名，默认 `X-API-Token` / `TRADING_MONITOR_API_TOKEN`。
- `market_api.timeout_seconds/max_retries/retry_backoff_seconds`：超时与瞬时错误重试。
- `market_api.request`：GET 参数名及毫秒时间单位。
- `market_api.response`：响应信封、K 线/交易列表路径和字段映射。
- `market_api.batch_size`：每批 context 请求的交易数。
- `lookback_15m`、`post_exit_15m`、`context_lookback_days`、`pre_entry_series_bars`、`during_max_bars`：行情窗口。
- `intervals.context`：默认 `30m`、`1h`、`4h`。
- `benchmark_symbols`：默认 `[]`。

原始行情 GET 调试示例：

```bash
python scripts/fetch_klines.py --raw \
  --platform BINANCE --symbol BTCUSDT --interval 15m \
  --start '2026-11-01T00:00:00+08:00' \
  --end '2026-11-02T00:00:00+08:00' \
  --output data/cache/raw/btc.json
```

`--start`/`--end` 也接受 epoch millis。

## 9. 测试

```bash
pip install -r requirements-dev.txt
python -m pytest
```

测试覆盖 CSV/XLSX ID、时间、ROI 解析，长 ID 文本和 UTF-8-SIG 兼容性；14 列原样导出；分页与 `reviewId ↔ trade_id` 映射；runKey 和断点恢复；401/403、非零业务 code、409 不重试；重复 PUT、批量发布单条失败继续并非零退出；failure 截断/脱敏；summary；evidence 交易主键校验；token 不出现在异常、日志和批次状态中。

效率与恢复测试还覆盖：研究任务按日期/symbol 共享并保留逐笔 cutoff、资产类型初始为 `unknown`、完成任务/profile 复用；digest 保留警告/快照和省略计数并支持窗口下钻；行情第二次运行零 API 调用、`--refresh`、配置变化、缓存篡改、未成熟 post-exit、批次失败 checkpoint、pending/旧缓存/hash/ID/symbol 拒绝；批次报告与 evidence 状态分类、结论章节提取和总结摘录。所有 HTTP 测试均使用 mock，不访问真实服务。

## 10. 故障排查

- `缺少必填的复盘时间范围`：在对话中补充开始/结束时间和开平仓口径，或明确选择全部历史；不要把缺失信息当成默认全部历史。
- `401/403`：确认 `TRADING_MONITOR_API_TOKEN` 与服务端一致，并确认 token 同时具有行情读取和 `/skill/review-batches/**` 复盘写入权限。
- `409 runKey/filter conflict`：恢复原筛选，或使用 `--resume-batch` 恢复目标批次；确认要开始新筛选时才使用 `--new-run`，并提供新的 `--scope-json`。
- `分页提前返回空页` 或 `total 发生变化`：不要把本地不完整数据当成完整批次；重新执行 `prepare --resume-batch <batchId>`。
- `evidence.trade.trade_id 必须与导出主键一致`：检查是否复制了其他交易的证据文件，或规范化过程是否改变了长 ID；不要用数字格式化后的 ID 覆盖原始主键。
- `Market data table doesn't exist`：先在 trading-monitor 数据库执行 `sql/market_kline.sql`。
- `PLATFORM_UNSUPPORTED`：当前没有该交易所 K 线适配器；保留警告并继续，不要替换合约。
- 行情为空或不完整：检查合约上市时间、时间范围、服务端日志和 `data_quality`；上游失败不会被当作成功的空数据。
- 第二次请求仍回源：检查 coverage 是否写入、平台/币种及 `interval_code='15m'` 是否一致；首次请求必须成功完整提交。
- 时间偏移：确认导出时间时区，重新解析时指定 `--timezone`。
- 新闻无法确认时间：在报告中标为未核实，不作为开仓时已知事实。
- 不确定哪些报告还需重做：运行 `batch_status.py`，查看 `status.md` 的 `reports_missing`、`reports_empty`、`conclusion_missing` 和 `conclusion_incomplete`；不要仅凭 `reports/` 中是否存在文件判断完成。
- 研究任务一直显示 incomplete：打开对应 `research/tasks/<task_id>.md`，补搜缺失时间窗并在确认完成后设置 `status: complete`，再重跑 `research_plan.py`。
- 资产身份无法确认：保留 `asset_type: unknown`，在报告数据质量与置信度中说明；不要根据 ticker 猜测底层公司，也不要套用不适用的解锁/链上事件。
- 摘要中 K 线被省略：这是正常的上下文压缩，不代表 evidence 缺数据；用 `evidence_digest.py` 指定 `--window` 和 `--all`/`--last` 读取原始完整窗口。
