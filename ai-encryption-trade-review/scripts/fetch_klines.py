#!/usr/bin/env python3
"""Fetch trade-review market windows from trading-monitor and cache them per trade."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd
from market_api import MarketApiClient, MarketApiError, load_config
from trade_review_utils import (
    json_safe,
    parse_cli_time,
    read_normalized_trades,
    safe_filename,
    utc_ms,
)

SKILL_DIR = Path(__file__).resolve().parents[1]


def build_options(config: dict[str, Any]) -> dict[str, Any]:
    """Map Skill window configuration to the context API's camelCase options."""
    intervals = config.get("intervals", {})
    primary = str(intervals.get("primary", "15m"))
    context = [str(item) for item in intervals.get("context", [])]
    requested_intervals = list(dict.fromkeys([primary, *context]))
    return {
        "intervals": requested_intervals,
        "benchmarkSymbols": list(config.get("benchmark_symbols", [])),
        "lookback15m": int(config.get("lookback_15m", 500)),
        "postExit15m": int(config.get("post_exit_15m", 40)),
        "contextLookbackDays": int(config.get("context_lookback_days", 30)),
        "preEntrySeriesBars": int(config.get("pre_entry_series_bars", 120)),
        "duringMaxBars": int(config.get("during_max_bars", 1000)),
    }


def text_value(value: object) -> str:
    """Read a CSV scalar without turning NaN into 'nan'."""
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def trade_request(row: pd.Series) -> dict[str, Any]:
    """Build one context API trade request."""
    request = {
        "tradeId": text_value(row["trade_id"]),
        "symbol": text_value(row["symbol"]).upper(),
        "openTime": utc_ms(row["open_time"]),
        "closeTime": utc_ms(row["close_time"]),
    }
    platform = text_value(row.get("platform", ""))
    if platform:
        request["platform"] = platform
    return request


def write_json(path: Path, payload: Any) -> None:
    """Write stable, UTF-8 JSON with pandas values normalized."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(json_safe(payload), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def base_manifest_entry(row: pd.Series) -> dict[str, Any]:
    """Create the common manifest fields for one trade."""
    return {
        "tradeId": text_value(row["trade_id"]),
        "symbol": text_value(row["symbol"]).upper(),
        "platform": text_value(row.get("platform", "")),
        "file": None,
        "status": "pending",
        "dataQuality": [],
        "error": None,
    }


def fetch_trade_contexts(
    trades: pd.DataFrame,
    client: MarketApiClient,
    output_dir: Path,
    batch_size: int,
) -> list[dict[str, Any]]:
    """Fetch valid trades in close-time batches and record per-trade outcomes."""
    entries = {
        text_value(row["trade_id"]): base_manifest_entry(row)
        for _, row in trades.iterrows()
    }
    valid_rows: list[pd.Series] = []
    for _, row in trades.iterrows():
        validation_error = text_value(row.get("validation_error", ""))
        if validation_error:
            entry = entries[text_value(row["trade_id"])]
            entry["status"] = "validation_failed"
            entry["error"] = validation_error
        else:
            valid_rows.append(row)

    valid_rows.sort(key=lambda row: utc_ms(row["close_time"]))
    options = build_options(client.root_config)
    market_dir = output_dir / "market"

    for start in range(0, len(valid_rows), batch_size):
        batch = valid_rows[start : start + batch_size]
        requests = [trade_request(row) for row in batch]
        try:
            responses = client.get_trade_context(requests, options)
            by_id = {
                text_value(item.get("tradeId", item.get("trade_id", ""))): item
                for item in responses
            }
        except MarketApiError as exc:
            for row in batch:
                entry = entries[text_value(row["trade_id"])]
                entry["status"] = "error"
                entry["error"] = str(exc)
            print(f"Batch {start // batch_size + 1} failed: {exc}")
            continue

        for row in batch:
            trade_id = text_value(row["trade_id"])
            entry = entries[trade_id]
            item = by_id.get(trade_id)
            if item is None:
                entry["status"] = "error"
                entry["error"] = "market API 响应缺少该 tradeId"
                continue
            target = market_dir / f"{safe_filename(trade_id)}.json"
            try:
                write_json(target, item)
            except OSError as exc:
                entry["status"] = "error"
                entry["error"] = f"写入行情缓存失败: {exc}"
                continue
            entry.update(
                {
                    "file": str(target),
                    "status": "ok",
                    "dataQuality": item.get("dataQuality", []),
                    "error": None,
                }
            )

    manifest = [entries[text_value(row["trade_id"])] for _, row in trades.iterrows()]
    write_json(output_dir / "manifest.json", manifest)
    return manifest


def run_raw(args: argparse.Namespace, client: MarketApiClient) -> None:
    """Run the lightweight GET endpoint debugging mode."""
    if not args.symbol or not args.start or not args.end:
        raise SystemExit("--raw requires --symbol, --start, and --end")
    payload = client.get_klines(
        args.symbol.upper(),
        args.interval,
        parse_cli_time(args.start),
        parse_cli_time(args.end),
        platform=args.platform,
    )
    if args.output:
        target = Path(args.output)
    else:
        target = (
            Path(args.output_dir)
            / "raw"
            / f"{safe_filename(args.platform or 'BINANCE')}_{safe_filename(args.symbol)}_{safe_filename(args.interval)}.json"
        )
    write_json(target, payload)
    print(
        f"{args.symbol.upper()} {args.interval}: {len(payload.get('klines', []))} candles, "
        f"cache={payload.get('cacheStatus', 'unknown')}, file={target}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trades", help="Normalized trades CSV")
    parser.add_argument("--config", default=str(SKILL_DIR / "config.yaml"))
    parser.add_argument("--output-dir", default="data/cache")
    parser.add_argument("--batch-size", type=int, help="Override market_api.batch_size")
    parser.add_argument("--raw", action="store_true", help="Call GET /market/klines once")
    parser.add_argument("--symbol")
    parser.add_argument("--platform")
    parser.add_argument("--interval", default="15m")
    parser.add_argument("--start", help="Raw start epoch millis or ISO-8601 time")
    parser.add_argument("--end", help="Raw end epoch millis or ISO-8601 time")
    parser.add_argument("--output", help="Raw JSON output path")
    args = parser.parse_args()

    config = load_config(args.config)
    client = MarketApiClient(config)
    if args.raw:
        run_raw(args, client)
        return
    if not args.trades:
        parser.error("--trades is required unless --raw is used")

    trades = read_normalized_trades(args.trades)
    batch_size = args.batch_size or int(config.get("market_api", {}).get("batch_size", 8))
    if batch_size <= 0:
        raise SystemExit("batch_size must be positive")
    manifest = fetch_trade_contexts(trades, client, Path(args.output_dir), batch_size)
    counts: dict[str, int] = {}
    for entry in manifest:
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
    print(f"Manifest: {Path(args.output_dir) / 'manifest.json'} ({counts})")


if __name__ == "__main__":
    main()
