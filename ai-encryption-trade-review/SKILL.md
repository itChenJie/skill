---
name: ai-encryption-trade-review
description: Analyze cryptocurrency futures review batches or CSV/XLSX exports. Pull the fixed server-side position batch, fetch event-safe EMA20/EMA120 and candle-pattern evidence from trading-monitor, research market context and coin news, write per-trade AI reports and batch summaries back, and record failures. Use when the user asks to复盘交易、分析交易记录、review trades, or analyze an exported trade file.
---

# AI Trade Review Skill

## Goal

Turn completed position rounds into evidence-based reviews. The default flow pulls a fixed review batch from trading-monitor, produces one report per position, writes each result back, and publishes a portfolio summary that accounts for successes, failures, missing market data, and unfinished items.

## Default workflow: server review batch

### 1. Collect the scope through conversation and prepare the fixed batch

Configure `TRADING_MONITOR_BASE_URL` (default `http://127.0.0.1:8089`) and `TRADING_MONITOR_API_TOKEN`. The token may come from the process environment or the Skill root's gitignored `.env`; process environment wins. Never put the token in `config.yaml`, CLI arguments, logs, reports, evidence, or `batch.json`.

Do **not** ask the user to edit `config.yaml` for each run. Collect the review scope in the conversation and pass it to `prepare` with `--scope-json`.

Required field control:

- `time_range` is required for every new batch. If the user did not provide a time range, STOP and ask: “要复盘哪个时间范围？请提供开始和结束时间；按平仓时间还是开仓时间筛选？也可以明确选择全部历史。”
- For a bounded range, collect both `start` and `end`, with an explicit timezone. Resolve relative phrases such as “本周” into exact dates using the current date and the user's timezone; state the resolved range before running. If the user's intent is ambiguous or only one boundary is available, ask a follow-up instead of guessing.
- `field` defaults to `closed` when the user asks for closed/completed positions. Use `opened` only when the user chooses opening-time filtering.
- `all_history: true` is valid only after the user explicitly chooses all history. Never infer it from missing time information, and never silently bypass the script's missing-time error.
- `account_id`, `symbol`, `direction`, and `limit` are optional. Omit them or set them to `null` when the user wants all accounts/symbols/directions or no extra limit. Ask only when the request itself is ambiguous about a specific optional filter.

Run from the Skill root with a complete scope. For example, this closed-time range covers Monday through Sunday in UTC+8:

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

Explicit all-history scope:

```bash
python scripts/review_batch.py prepare --config config.yaml \
  --scope-json '{"time_range":{"all_history":true}}'
```

`--scope-json` replaces the conversational review filters for that run. The `config.yaml` file normally needs no per-run edits: it supplies `review.page_size`, timezone, and market API settings. Legacy opened/closed time fields in `config.yaml` are accepted only as complete, timezone-aware start/end pairs; incomplete or reversed legacy ranges are rejected. Conversational runs should use `--scope-json`.

The command generates and persists a non-secret `runKey`, creates or idempotently recovers the server batch, and pulls every review page. It prints the batch directory, total count, and exact next commands. The directory is:

```text
data/output/batches/<batchId>/
├── batch.json          # runKey、batch、分页统计、reviewId ↔ trade_id
├── trades.csv          # 服务端 exportHeaders/exportValues 原样写入的 14 列
├── cache/              # 行情 manifest 与 market/<trade_id>.json
├── evidence/           # generate_report.py 生成的证据 JSON
├── reports/            # 逐笔 <trade_id>.md
├── trades.normalized.csv
└── summary.md          # 批次总结
```

`trades.csv` preserves the exported ID, ROI, time, and numeric strings. Do not reformat the ID or pass it through a numeric spreadsheet conversion. `parse_trades.py` reads CSV IDs as text and supports UTF-8-SIG/GB18030.

If preparation is interrupted after batch creation, rerun `prepare` without a new scope to reuse the pending request and `runKey`, or resume a known batch:

```bash
python scripts/review_batch.py prepare --resume-batch <batchId>
```

Resuming a fixed batch with `--resume-batch` does not require `time_range`. Local `batch.json` takes precedence for the run key and mapping. `--new-run` explicitly abandons an unfinished pending run key and starts another selection, so it requires a newly confirmed `time_range`. Do not change filters while reusing a pending run key; the server rejects conflicting selections.

### 2. Normalize trade facts

Use the exact command printed by `prepare`, normally:

```bash
python scripts/parse_trades.py \
  --input data/output/batches/<batchId>/trades.csv \
  --output data/output/batches/<batchId>/trades.normalized.csv \
  --timezone Asia/Shanghai
```

Each row is one completed position round, potentially containing multiple adds/reduces. Invalid rows are marked in `validation_error`; do not silently guess missing symbols, directions, times, or prices.

### 3. Fetch market windows from trading-monitor

```bash
python scripts/fetch_klines.py \
  --trades data/output/batches/<batchId>/trades.normalized.csv \
  --config config.yaml \
  --output-dir data/output/batches/<batchId>/cache
```

The server fetches and persists Binance USD-M klines in MySQL. Repeated requests for the same platform, symbol, interval, and time range read the database first; only uncovered gaps call Binance.

Default windows: 500 closed 15m candles before entry, the holding period, 40 candles after exit, plus 30m/1h/4h context. `benchmark_symbols` is empty by default; BTC/ETH research can still use WebSearch.

Responses and per-trade errors are saved under `cache/market/<trade_id>.json` and `cache/manifest.json`. These are evidence copies, not the server's long-term K-line store. OKX and unsupported platforms retain platform/data-quality warnings; never substitute a Binance contract or invent candles. An API failure is not a successful empty market response.

### 4. Assemble per-trade evidence

```bash
python scripts/generate_report.py \
  --trades data/output/batches/<batchId>/trades.normalized.csv \
  --cache-dir data/output/batches/<batchId>/cache \
  --output-dir data/output/batches/<batchId>/evidence
```

This only merges normalized trade facts, server market windows, and warnings. It does not calculate indicators or select event-time snapshots. EMA20/EMA120, slopes, candle patterns, `entrySnapshot`, `exitSnapshot`, `preEntry`, `during`, and `postExit` come from trading-monitor. Read them from `market_data.<SYMBOL>.<interval>` in each evidence JSON.

Use only candles closed at the relevant event for entry/exit decisions. `postExit` is hindsight/outcome evidence only. Preserve warnings for unsupported platforms, missing cache, upstream failure, warmup insufficiency, truncation, and incomplete higher timeframes. Never recompute or invent server indicator values.

### 5. Research market context with WebSearch

For every trade, research separately:

1. BTC and ETH market movement around entry (default window: 24h before entry; widen to 72h only if useful).
2. Coin/project-specific news published before entry.
3. Relevant macro or market-wide events (CPI, FOMC, ETF flows, exchange incidents, liquidations, regulatory events) when they overlap the trade window.

Search using the exact coin/project name and symbol plus terms such as announcement, listing, exploit, unlock, liquidation, price surge/drop. Prefer primary sources and reputable outlets.

- Record headline, publisher, publication timestamp/timezone, URL, and a one-sentence relevance note.
- Distinguish publication time from event time.
- News published after entry must not justify or criticize the entry decision; it may be discussed only in holding/exit analysis.
- If publication time cannot be verified, label it “时间未核实” and do not treat it as confirmed pre-entry evidence.
- Do not claim news caused a price move unless evidence supports the link. If no relevant news is found, say so; do not manufacture it.

### 6. Produce and write back each review

Read `prompts/trade_review.md`, `references/technical_rules.md`, `references/market_research.md`, and `references/report_template.md`.

For each trade, create:

```text
data/output/batches/<batchId>/reports/<trade_id>.md
```

Include trade facts and data-quality notes, entry decision quality using only entry-time information, holding-period risk management, exit decision quality using only exit-time information, what worked and what did not, one actionable improvement, source links and confidence. Evaluate decisions separately from PnL.

Publish one report by exact trade ID:

```bash
python scripts/review_batch.py publish \
  --batch-id <batchId> --trade-id <trade_id>
```

Or publish every trade that already has a local report:

```bash
python scripts/review_batch.py publish --batch-id <batchId> --all
```

`--all` continues after individual failures and exits non-zero if any upload fails. Repeating `publish` is safe: it sends the current Markdown and evidence with PUT. Evidence must be a JSON object and `evidence.trade.trade_id` must exactly match the exported primary key in `batch.json`; otherwise the upload is rejected. Fix the mismatch rather than changing the ID to make validation pass.

If the AI review itself cannot be completed because required facts or evidence are unusable, record a failure instead of inventing a report:

```bash
python scripts/review_batch.py failure \
  --batch-id <batchId> --trade-id <trade_id> \
  --message '简明的失败原因'
```

The message is redacted and limited to 2000 characters. Never include the API token. A failed HTTP upload is not the same as a failed trade review; retry `publish` after fixing connectivity or local files.

### 7. Produce and publish the batch summary

Write:

```text
data/output/batches/<batchId>/summary.md
```

The summary must cover **all positions in the batch**, not only profitable or successfully reviewed trades. Use `trades.csv`, `batch.json`, server batch counts, evidence warnings, and failure records to account for:

- completed reviews;
- failed reviews and their reasons;
- missing or failed market-data fetching and unsupported platforms;
- pending/unfinished items and any selection limit;
- invalid trade rows and other data-quality gaps.

Summarize trade count, win rate and realized PnL only when quote/account units are consistent, ROI distribution, long/short split, symbol concentration, recurring entry/exit mistakes, and repeatable strengths. Do not infer account-wide performance from a partial export. If coverage is incomplete, state exactly which IDs or groups are excluded from performance calculations.

Publish the summary:

```bash
python scripts/review_batch.py summary --batch-id <batchId>
```

The local Markdown must be non-empty. The command sends it unchanged to the batch summary endpoint.

## Manual file fallback

Use this only when no server review batch is available. It retains the original CSV/XLSX workflow and does not provide `reviewId` mappings or server write-back:

```bash
python scripts/parse_trades.py \
  --input data/input/trades.xlsx \
  --output data/output/trades.normalized.csv

python scripts/fetch_klines.py \
  --trades data/output/trades.normalized.csv \
  --output-dir data/cache

python scripts/generate_report.py \
  --trades data/output/trades.normalized.csv \
  --cache-dir data/cache \
  --output-dir data/output/evidence
```

Write manual reports under `data/output/reports/<trade_id>.md` and the overall summary under `data/output/portfolio_summary.md`. Do not call `publish` or `failure` for this mode unless a `batch.json` mapping was separately prepared.

## Output rules

- Write in Chinese unless the user requests otherwise.
- Clearly label facts, calculations, interpretation, and uncertainty.
- Cite web research with clickable source URLs in each report.
- Never invent candles, prices, indicators, timestamps, news, IDs, or source links.
- Never use future information to judge an earlier decision.
- Do not provide a trade signal or tell the user to open/close a live position. This is retrospective analysis, not investment advice.
- If data is insufficient, state exactly what is missing and lower confidence rather than filling gaps.

See `README.md` for configuration, API permissions, local state, troubleshooting, and complete command examples.
