#!/usr/bin/env python3
"""Fetch trade-review market windows from trading-monitor and cache them per trade."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from market_api import MarketApiClient, MarketApiError, load_config
from trade_review_utils import (
    parse_cli_time,
    read_normalized_trades,
    safe_filename,
    sha256_file,
    utc_ms,
    write_json_atomic,
)

SKILL_DIR = Path(__file__).resolve().parents[1]
# v3: context responses include each trade's exact queryRange for chart recovery.
CACHE_SCHEMA_VERSION = 3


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
    """Write stable, UTF-8 JSON through an atomic replace."""
    write_json_atomic(path, payload)


def canonical_hash(payload: Any) -> str:
    """Hash JSON value with deterministic key ordering."""
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def request_hash(row: pd.Series, options: dict[str, Any]) -> str:
    """Identify the exact trade request and market-data options."""
    return canonical_hash(
        {
            "cacheSchemaVersion": CACHE_SCHEMA_VERSION,
            "trade": trade_request(row),
            "options": options,
        }
    )


def interval_minutes(interval: str) -> int:
    """Parse supported candle intervals such as 15m, 1h, and 4h."""
    match = re.fullmatch(r"(\d+)([mhd])", interval.strip().lower())
    if not match:
        return 0
    value = int(match.group(1))
    unit = match.group(2)
    multiplier = {"m": 1, "h": 60, "d": 1440}[unit]
    return value * multiplier


def post_exit_wait_ms(options: dict[str, Any]) -> int:
    """Wait until post-exit bars and the highest timeframe can close."""
    intervals = options.get("intervals", ["15m"])
    max_interval = max((interval_minutes(str(item)) for item in intervals), default=15)
    post_exit_minutes = int(options.get("postExit15m", 40)) * 15
    return (post_exit_minutes + max_interval) * 60 * 1000


def window_is_complete(row: pd.Series, options: dict[str, Any], now_ms: int) -> bool:
    """Return whether the requested post-exit observation window is final."""
    close_time = utc_ms(row["close_time"])
    return now_ms >= close_time + post_exit_wait_ms(options)


def load_previous_manifest(output_dir: Path) -> dict[str, dict[str, Any]]:
    """Load prior entries by trade ID, accepting list and envelope shapes."""
    path = output_dir / "manifest.json"
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(payload, dict):
        payload = payload.get("trades", payload.get("entries", []))
    if not isinstance(payload, list):
        return {}
    return {
        str(entry["tradeId"]): entry
        for entry in payload
        if isinstance(entry, dict) and entry.get("tradeId")
    }


def reusable_cache_entry(
    row: pd.Series,
    entry: dict[str, Any],
    target: Path,
    request_digest: str,
    options: dict[str, Any],
    now_ms: int,
) -> bool:
    """Check all conditions required to skip a network fetch safely."""
    if entry.get("status") != "ok" or entry.get("requestHash") != request_digest:
        return False
    expected_response_hash = text_value(entry.get("responseSha256", ""))
    if not expected_response_hash or not target.is_file():
        return False
    if not window_is_complete(row, options, now_ms):
        return False
    try:
        return sha256_file(target) == expected_response_hash
    except OSError:
        return False


def fetched_at_iso(now_ms: int) -> str:
    """Render the fetch timestamp in UTC."""
    return datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).isoformat()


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
        "requestHash": None,
        "responseSha256": None,
        "fetchedAt": None,
        "reused": False,
    }


def fetch_trade_contexts(
    trades: pd.DataFrame,
    client: MarketApiClient,
    output_dir: Path,
    batch_size: int,
    *,
    refresh: bool = False,
    now_ms: int | None = None,
) -> list[dict[str, Any]]:
    """Fetch missing/stale trades, reuse final caches, and checkpoint progress."""
    current_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    row_ids = [text_value(row["trade_id"]) for _, row in trades.iterrows()]
    entries = {
        trade_id: base_manifest_entry(row)
        for trade_id, (_, row) in zip(row_ids, trades.iterrows(), strict=True)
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

    options = build_options(client.root_config)
    previous = load_previous_manifest(output_dir)
    market_dir = output_dir / "market"
    pending_rows: list[pd.Series] = []

    for row in valid_rows:
        trade_id = text_value(row["trade_id"])
        entry = entries[trade_id]
        digest = request_hash(row, options)
        target = market_dir / f"{safe_filename(trade_id)}.json"
        entry["requestHash"] = digest
        old_entry = previous.get(trade_id, {})
        if not refresh and reusable_cache_entry(
            row,
            old_entry,
            target,
            digest,
            options,
            current_ms,
        ):
            entry.update(
                {
                    "file": str(target),
                    "status": "ok",
                    "dataQuality": old_entry.get("dataQuality", []),
                    "error": None,
                    "responseSha256": old_entry.get("responseSha256"),
                    "fetchedAt": old_entry.get("fetchedAt"),
                    "reused": True,
                }
            )
        else:
            pending_rows.append(row)

    def checkpoint() -> None:
        manifest = [entries[trade_id] for trade_id in row_ids]
        write_json(output_dir / "manifest.json", manifest)

    checkpoint()
    pending_rows.sort(key=lambda row: utc_ms(row["close_time"]))

    for start in range(0, len(pending_rows), batch_size):
        batch = pending_rows[start : start + batch_size]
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
            checkpoint()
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
                response_digest = sha256_file(target)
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
                    "responseSha256": response_digest,
                    "fetchedAt": fetched_at_iso(current_ms),
                    "reused": False,
                }
            )
        checkpoint()

    return [entries[trade_id] for trade_id in row_ids]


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trades", help="Normalized trades CSV")
    parser.add_argument("--config", default=str(SKILL_DIR / "config.yaml"))
    parser.add_argument("--output-dir", default="data/cache")
    parser.add_argument("--batch-size", type=int, help="Override market_api.batch_size")
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Ignore reusable local caches and fetch every valid trade",
    )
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
        return 0
    if not args.trades:
        parser.error("--trades is required unless --raw is used")

    trades = read_normalized_trades(args.trades)
    batch_size = args.batch_size or int(config.get("market_api", {}).get("batch_size", 8))
    if batch_size <= 0:
        raise SystemExit("batch_size must be positive")
    manifest = fetch_trade_contexts(
        trades,
        client,
        Path(args.output_dir),
        batch_size,
        refresh=args.refresh,
    )
    counts: dict[str, int] = {}
    reused = 0
    for entry in manifest:
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        reused += int(bool(entry.get("reused")))
    print(
        f"Manifest: {Path(args.output_dir) / 'manifest.json'} ({counts}), "
        f"reused={reused}"
    )
    return 1 if counts.get("error", 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
