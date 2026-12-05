---
name: ai-encryption-trade-review
description: Analyze crypto, stock/ETF-token, and other trading review batches or CSV/XLSX exports. Pull the fixed server-side position batch, fetch event-safe EMA20/EMA120 and candle-pattern evidence from trading-monitor, identify the actual asset instead of assuming every *USDT symbol is crypto, reuse batch-level market research, write per-trade AI reports and batch summaries back, and record failures. Use when the user asks to复盘交易、分析交易记录、review trades, or analyze an exported trade file.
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
├── cache/              # 行情 manifest、checkpoint 与 market/<trade_id>.json
├── evidence/           # 本地完整证据 JSON（AI/digest/下钻）；digests/ 为模型摘要
├── research/           # plan、资产身份 profile、共享研究任务笔记
├── reports/            # 逐笔 <trade_id>.md
├── trades.normalized.csv
├── status.json / status.md / report_conclusions.md
└── summary.md          # 批次总结
```

`trades.csv` preserves the exported ID, ROI, time, and numeric strings. Do not reformat the ID or pass it through a numeric spreadsheet conversion. `parse_trades.py` reads CSV IDs as text and supports UTF-8-SIG/GB18030.

If preparation is interrupted after batch creation, rerun `prepare` without a new scope to reuse the pending request and `runKey`, or resume a known batch:

```bash
python scripts/review_batch.py prepare --resume-batch <batchId>
```

Resuming a fixed batch with `--resume-batch` does not require `time_range`. Local `batch.json` takes precedence for the run key and mapping. `--new-run` explicitly abandons an unfinished pending run key and starts another selection, so it requires a newly confirmed `time_range`. Do not change filters while reusing a pending run key; the server rejects conflicting selections.

When resuming report work, inspect completion before drafting:

```bash
python scripts/batch_status.py --batch-dir data/output/batches/<batchId>
```

Only missing, empty, or conclusion-incomplete reports need generation or repair. Do not regenerate a report that already has a conclusion and confidence section unless the user asks for a redo. `status.md` lists exact outstanding IDs; `report_conclusions.md` contains only extracted conclusion sections for summary work. The status command reads reports/evidence and writes these three local status files; it does not upload anything.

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

Responses and per-trade errors are saved under `cache/market/<trade_id>.json` and `cache/manifest.json`. These are evidence copies, not the server's long-term K-line store. The manifest is checkpointed after each API batch. A matching, hash-verified `ok` response is reused only after its post-exit/higher-timeframe window is complete; recent or incomplete windows are fetched again. Use `--refresh` only when all entries must bypass local reuse. After interruption, rerun the same command and completed entries can be reused while `pending`/`error` entries are retried. A failed refresh never substitutes stale cache for the current evidence. OKX and unsupported platforms retain platform/data-quality warnings; never substitute a Binance contract or invent candles. An API failure is not a successful empty market response.

### 4. Assemble per-trade evidence

```bash
python scripts/generate_report.py \
  --trades data/output/batches/<batchId>/trades.normalized.csv \
  --cache-dir data/output/batches/<batchId>/cache \
  --output-dir data/output/batches/<batchId>/evidence
```

This only merges normalized trade facts, server market windows, and warnings. It does not calculate indicators or select event-time snapshots. EMA20/EMA120, slopes, candle patterns, `entrySnapshot`, `exitSnapshot`, `entryEventCandle`, `exitEventCandle`, `preEntry`, `during`, and `postExit` come from trading-monitor. They remain in full local `evidence/<trade_id>.json` under `market_data.<SYMBOL>.<interval>` for AI analysis, digest rendering, audit, and drilldown. Publishing does not send those full OHLC windows: it uploads a compact projection with timestamp-only `windowBoundaries`. The two event-candle fields are chart/audit-only: they may contain post-event price action and must not enter lookahead-safe AI reasoning windows.

The command also writes `evidence/digests/<trade_id>.md`: trade facts, every data-quality warning, entry/exit snapshots, representative candles, extremes, and explicit omission counts. **Start each report from this digest, not the full JSON.** The full local evidence remains byte-for-byte unchanged for AI/digest/drilldown; only a compact copy without full OHLC windows is uploaded. When a specific omitted range matters, drill into only that window:

```bash
python scripts/evidence_digest.py \
  --evidence data/output/batches/<batchId>/evidence/<trade_id>.json \
  --interval 15m --window during --last 30
# Add --all only when the complete window is necessary.
```

Omitted rows are not missing data. When judging earlier pre-entry structure, a long holding path, or a specific reversal outside the displayed representatives, request the relevant earlier range or `--all` for that window instead of assuming the recent bars tell the whole story. Use only candles closed at the relevant event for entry/exit decisions. `postExit` is hindsight/outcome evidence only. Preserve warnings for unsupported platforms, missing cache, upstream failure, warmup insufficiency, truncation, and incomplete higher timeframes. Never recompute or invent server indicator values.

### 5. Build one research plan and reuse shared searches

Generate the batch plan after parsing trades:

```bash
python scripts/research_plan.py \
  --trades data/output/batches/<batchId>/trades.normalized.csv \
  --config config.yaml \
  --output-dir data/output/batches/<batchId>/research
```

Read `research/plan.md` once per batch. It groups valid trades by configured-timezone date into `market:<date>` and `asset:<SYMBOL>:<date>` tasks. Every task retains each trade's exact `open_time`, `close_time`, and `entry_search_start`; sharing a task never grants permission to use another trade's cutoff.

#### Identify each asset once

A platform symbol ending in `USDT` does **not** prove that the asset is a cryptocurrency. Before asset-specific searches, resolve each unique symbol and write/reuse `research/assets/<SYMBOL>.md` with simple frontmatter:

```yaml
---
status: complete          # complete only after verification; otherwise draft or unknown
asset_type: stock         # crypto | stock | etf | tokenized_stock | tokenized_etf | index | commodity | other | unknown
underlying: 公司/ETF 名称与代码；无法确认则留空
---
```

Record the verified underlying, issuer/venue, source URLs, trading session, and any tokenized-stock/ETF redemption, collateral, liquidity, premium/discount, or platform restrictions. If identity or mapping cannot be verified, keep `unknown`, state the limitation in the report, and lower confidence. Never guess from the ticker alone.

- **Crypto assets:** project announcements, token unlocks, listings/delistings, exploits, governance, on-chain anomalies, and exchange incidents.
- **Stocks/ETFs:** company earnings and guidance, SEC/exchange filings, corporate actions, products/regulation/industry events, ETF holdings, flows, leverage/inverse mechanics, and issuer announcements. Do not apply token-unlock or smart-contract exploit questions to an underlying company.
- **Tokenized stocks/ETFs:** separately research the underlying market and the token venue. A 24/7 token price move is not automatically a cash-market session move; distinguish underlying trading hours from token trading and venue-specific risks.

Market tasks cover BTC/ETH, macro, liquidity, regulation, and relevant stock-market/industry/session conditions. These are shared facts, not shared conclusions.

#### Execute each task once

For each missing or incomplete task:

1. Search only the scope and window in `research/plan.md`, following `references/market_research.md`.
2. Write findings to `research/tasks/<task_id>.md`. Mark the note with frontmatter `status: complete` only when the useful scope has been covered; leave it incomplete if searches failed or time gaps remain.
3. Rerun `research_plan.py` after updating notes to refresh task status. Reuse complete tasks directly and search only missing facts or explicit time gaps.
4. Work through reports by research task/time cluster where practical. Load the relevant market/asset notes once and apply each trade's own time boundaries; do not repeat the same BTC/ETH, macro, or asset search for every trade.

For every fact, record headline, publisher, publication timestamp/timezone, event time, URL, relevant `trade_ids`, and a one-sentence relevance note. Prefer primary sources appropriate to the asset class.

- Publication time and event time are different.
- For a given trade, information published after its open must not justify or criticize the entry; it may be used only for holding/exit analysis when available by that later cutoff.
- Information published after that trade's close is post-exit observation only.
- If publication time cannot be verified, label it “时间未核实” and do not treat it as confirmed pre-entry evidence.
- Do not claim news caused a price move unless evidence supports the link. If no relevant news is found, say so; do not manufacture it.

### 6. Produce and write back each review

Read `prompts/trade_review.md`, `references/technical_rules.md`, `references/market_research.md`, and `references/report_template.md` once per batch, then reuse those instructions while drafting. Do not reread the rule files before every trade.

For each outstanding trade, read its evidence digest and the relevant asset profile/shared task notes. Create:

```text
data/output/batches/<batchId>/reports/<trade_id>.md
```

Use the exact `## 6. 复盘结论` and `### 置信度` headings so `batch_status.py` can detect completion. Include trade facts, verified asset identity, data-quality notes, entry decision quality using only entry-time information, holding-period risk management, exit decision quality using only exit-time information, what worked and what did not, actionable improvements, source links and confidence. Evaluate decisions separately from PnL.

After repairing or adding reports, rerun `batch_status.py` to update completion counts and conclusion excerpts. Publishing `--all` still intentionally visits every local report and repeats PUTs; status-based skipping applies to AI regeneration, not to the publish command's default semantics.

Publish one report by exact trade ID:

```bash
python scripts/review_batch.py publish \
  --batch-id <batchId> --trade-id <trade_id>
```

Or publish every trade that already has a local report:

```bash
python scripts/review_batch.py publish --batch-id <batchId> --all
```

`--all` continues after individual failures and exits non-zero if any upload fails. Repeating `publish` is safe: it sends the current Markdown and a deterministic compact evidence copy with PUT. The publisher hashes the exact local full-evidence file bytes, records that digest in `evidenceCompaction.originalEvidenceSha256`, preserves metadata/query ranges/warnings and unknown fields, and replaces the seven candle windows with counts and open-time boundaries. It never rewrites the local full JSON. Evidence must be a JSON object and `evidence.trade.trade_id` must exactly match the exported primary key in `batch.json`; otherwise the upload is rejected. Fix the mismatch rather than changing the ID to make validation pass.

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

Before writing the summary, run `batch_status.py` and read `status.md` plus `report_conclusions.md`. Do not read every full report by default. Open only reports whose conclusion is missing/incomplete or whose details are needed to verify a recurring pattern.

The summary must cover **all positions in the batch**, not only profitable or successfully reviewed trades. Use `trades.csv`, `batch.json`, `status.json`, conclusion excerpts, evidence warnings, and failure records to account for:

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

python scripts/research_plan.py \
  --trades data/output/trades.normalized.csv \
  --config config.yaml \
  --output-dir data/output/research
```

Write manual reports under `data/output/reports/<trade_id>.md`, starting from `data/output/evidence/digests/<trade_id>.md`, and the overall summary under `data/output/portfolio_summary.md`. Reuse `data/output/research/` for asset profiles and shared task notes. Do not call `publish`, `failure`, or `batch_status.py` for this mode unless a `batch.json` mapping was separately prepared.

## Output rules

- Write in Chinese unless the user requests otherwise.
- Clearly label facts, calculations, interpretation, and uncertainty.
- Cite web research with clickable source URLs in each report.
- Never invent candles, prices, indicators, timestamps, news, IDs, or source links.
- Never use future information to judge an earlier decision.
- Do not provide a trade signal or tell the user to open/close a live position. This is retrospective analysis, not investment advice.
- If data is insufficient, state exactly what is missing and lower confidence rather than filling gaps.

See `README.md` for configuration, API permissions, local state, troubleshooting, and complete command examples.
