#!/usr/bin/env python3
"""Render compact, lossless-on-demand views of full trade evidence JSON."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WINDOW_NAMES = ("preEntry", "during", "postExit")
FLAG_NAMES = {
    "bullish_engulfing": "bullEng",
    "bearish_engulfing": "bearEng",
    "inside_bar": "inside",
    "long_lower_wick": "longLowWick",
    "long_upper_wick": "longUpWick",
}


def number(value: object) -> str:
    """Format numeric market values without noisy trailing zeros."""
    if value is None or value == "":
        return "-"
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return str(value)
    if numeric.is_integer():
        return str(int(numeric))
    return f"{numeric:.8g}"


def percent(value: object) -> str:
    """Format an already-percentage server field."""
    if value is None or value == "":
        return "-"
    try:
        return f"{float(value):.4g}%"
    except (TypeError, ValueError):
        return str(value)


def candle_time(value: object) -> str:
    """Render epoch-millis candle open time in UTC."""
    if value is None:
        return "-"
    try:
        millis = int(value)
    except (TypeError, ValueError):
        return str(value)
    return datetime.fromtimestamp(millis / 1000, tz=timezone.utc).strftime("%m-%d %H:%M")


def flags(candle: dict[str, Any]) -> str:
    """List server-provided candle pattern flags."""
    enabled = [label for field, label in FLAG_NAMES.items() if candle.get(field)]
    return ",".join(enabled) if enabled else "-"


def render_candle(candle: dict[str, Any]) -> str:
    """Render one compact OHLC/EMA/pattern row."""
    return (
        f"  {candle_time(candle.get('open_time'))} "
        f"O{number(candle.get('open'))} H{number(candle.get('high'))} "
        f"L{number(candle.get('low'))} C{number(candle.get('close'))} "
        f"e20={number(candle.get('ema20'))} e120={number(candle.get('ema120'))} "
        f"[{flags(candle)}]"
    )


def render_snapshot(name: str, candle: dict[str, Any]) -> list[str]:
    """Render entry/exit snapshots with their key server indicators."""
    if not isinstance(candle, dict) or not candle:
        return [f"  {name}: 无数据"]
    return [
        f"  {name} {candle_time(candle.get('open_time'))} "
        f"O{number(candle.get('open'))} H{number(candle.get('high'))} "
        f"L{number(candle.get('low'))} C{number(candle.get('close'))} | "
        f"e20={number(candle.get('ema20'))} e120={number(candle.get('ema120'))} "
        f"slope20_4={percent(candle.get('ema20_slope_pct_4'))} "
        f"slope120_8={percent(candle.get('ema120_slope_pct_8'))} "
        f"gap={percent(candle.get('ema_gap_pct'))} "
        f"CvsE20={percent(candle.get('close_to_ema20_pct'))} "
        f"vol={number(candle.get('volume'))} flags={flags(candle)}"
    ]


def extreme_candles(candles: list[dict[str, Any]], field: str, lowest: bool) -> set[int]:
    """Find the index of the lowest low or highest high."""
    candidates = [
        index
        for index, candle in enumerate(candles)
        if isinstance(candle.get(field), (int, float))
    ]
    if not candidates:
        return set()
    selector = min if lowest else max
    return {selector(candidates, key=lambda index: float(candles[index][field]))}


def representative_indices(candles: list[dict[str, Any]], head: int, tail: int) -> set[int]:
    """Select boundary and extreme candles while keeping output bounded."""
    indices = set(range(min(head, len(candles))))
    indices.update(range(max(0, len(candles) - tail), len(candles)))
    indices.update(extreme_candles(candles, "low", lowest=True))
    indices.update(extreme_candles(candles, "high", lowest=False))
    return indices


def render_extreme_summary(candles: list[dict[str, Any]]) -> str:
    """Summarize window extremes without recalculating EMA or patterns."""
    lows = [candle for candle in candles if isinstance(candle.get("low"), (int, float))]
    highs = [candle for candle in candles if isinstance(candle.get("high"), (int, float))]
    parts: list[str] = []
    if lows:
        lowest = min(lows, key=lambda candle: float(candle["low"]))
        parts.append(f"minLow={number(lowest['low'])}@{candle_time(lowest.get('open_time'))}")
    if highs:
        highest = max(highs, key=lambda candle: float(candle["high"]))
        parts.append(f"maxHigh={number(highest['high'])}@{candle_time(highest.get('open_time'))}")
    return "  " + " ".join(parts) if parts else ""


def render_series(
    block: dict[str, Any],
    name: str,
    *,
    recent_pre_entry: int,
    during_head: int,
    during_tail: int,
    post_exit_head: int,
    post_exit_tail: int,
) -> list[str]:
    """Render one candle window and explicitly report omitted rows."""
    candles = block.get(name, [])
    if not isinstance(candles, list):
        return [f"  {name}: 数据格式异常"]
    if not candles:
        return [f"  {name} total=0"]

    total = len(candles)
    if name == "preEntry":
        selected = set(range(max(0, total - recent_pre_entry), total))
        selection_label = f"last {min(recent_pre_entry, total)}"
    elif name == "during":
        selected = representative_indices(candles, during_head, during_tail)
        selection_label = "first/last+extremes"
    else:
        selected = representative_indices(candles, post_exit_head, post_exit_tail)
        selection_label = "first/last+extremes"

    omitted = total - len(selected)
    lines = [
        f"  {name} total={total} showing={selection_label} omitted={omitted}"
    ]
    extremes = render_extreme_summary(candles)
    if extremes:
        lines.append(extremes)
    for index in sorted(selected):
        lines.append(render_candle(candles[index]))
    if omitted:
        lines.append(
            f"  省略 {omitted} 根；需要完整窗口时运行 evidence_digest.py "
            f"--evidence <full_evidence.json> --interval <interval> --window {name} --all"
        )
    return lines


def render_digest(
    evidence: dict[str, Any],
    *,
    primary_interval: str = "15m",
    evidence_path: Path | None = None,
    recent_primary: int = 12,
    recent_context: int = 6,
    during_head: int = 3,
    during_tail: int = 3,
    post_exit_head: int = 3,
    post_exit_tail: int = 2,
) -> str:
    """Render the model-facing digest while retaining all quality warnings."""
    trade = evidence.get("trade", {})
    lines = [
        f"# trade_id={trade.get('trade_id', '-')} {trade.get('symbol', '-')} "
        f"{trade.get('side', '-')}",
        "",
        "## 交易事实",
        (
            f"platform={trade.get('platform', '-')} open={trade.get('open_time', '-')} "
            f"close={trade.get('close_time', '-')}"
        ),
        (
            f"entry={number(trade.get('entry_price'))} exit={number(trade.get('exit_price'))} "
            f"qty={number(trade.get('max_qty'))} pnl={number(trade.get('realized_pnl'))} "
            f"roi={number(trade.get('roi'))} leverage={number(trade.get('leverage'))}"
        ),
        "",
        "## 数据质量",
    ]
    quality = evidence.get("data_quality", [])
    if not quality:
        lines.append("- 无")
    for warning in quality:
        if isinstance(warning, (dict, list)):
            warning = json.dumps(warning, ensure_ascii=False, sort_keys=True)
        lines.append(f"- {warning}")

    market_data = evidence.get("market_data", {})
    if not isinstance(market_data, dict) or not market_data:
        lines.extend(["", "## 行情", "- 无可用 market_data"])
    for symbol, intervals in market_data.items():
        if not isinstance(intervals, dict):
            continue
        for interval, block in intervals.items():
            if not isinstance(block, dict):
                continue
            recent = recent_primary if interval == primary_interval else recent_context
            lines.extend(
                [
                    "",
                    f"## {symbol} {interval}",
                    (
                        f"cacheStatus={block.get('cacheStatus', '-')} "
                        f"totalDuringBars={block.get('totalDuringBars', '-')} "
                        f"duringTruncated={block.get('duringTruncated', '-')} "
                        f"warnings={block.get('warnings', '-')}"
                    ),
                ]
            )
            lines.extend(render_snapshot("entrySnapshot", block.get("entrySnapshot", {})))
            lines.extend(render_snapshot("exitSnapshot", block.get("exitSnapshot", {})))
            for window in WINDOW_NAMES:
                lines.extend(
                    render_series(
                        block,
                        window,
                        recent_pre_entry=recent,
                        during_head=during_head,
                        during_tail=during_tail,
                        post_exit_head=post_exit_head,
                        post_exit_tail=post_exit_tail,
                    )
                )

    lines.extend(
        [
            "",
            "## 完整证据与下钻",
            f"full_evidence={evidence_path if evidence_path else '<evidence_json>'}",
            "本地完整 JSON 保留全部 K 线，供 AI/digest/审计和下钻；发布只上传紧凑副本，不上传完整 OHLC 窗口。",
            "示例：python scripts/evidence_digest.py --evidence <full_evidence.json> "
            f"--interval {primary_interval} --window preEntry --all",
            "",
        ]
    )
    return "\n".join(lines)


def render_window(
    evidence: dict[str, Any],
    *,
    interval: str,
    window: str,
    symbol: str = "",
    all_rows: bool = False,
    last: int = 30,
) -> str:
    """Render one requested window for targeted context drill-down."""
    market_data = evidence.get("market_data", {})
    symbols = [symbol] if symbol else list(market_data)
    lines: list[str] = []
    found = False
    for current_symbol in symbols:
        intervals = market_data.get(current_symbol, {})
        block = intervals.get(interval) if isinstance(intervals, dict) else None
        if not isinstance(block, dict) or window not in block:
            continue
        found = True
        value = block[window]
        header = f"symbol={current_symbol} interval={interval} window={window}"
        if isinstance(value, dict):
            lines.extend([header, render_snapshot(window, value)])
            continue
        if not isinstance(value, list):
            lines.extend([header, "数据格式异常"])
            continue
        rows = value if all_rows else value[-max(1, last) :]
        lines.append(
            f"{header} total={len(value)} showing={len(rows)} "
            f"mode={'all' if all_rows else 'last'}"
        )
        lines.extend(render_candle(candle) for candle in rows if isinstance(candle, dict))
    if not found:
        return f"未找到 symbol={symbol or '*'} interval={interval} window={window}"
    return "\n".join(lines)


def main() -> None:
    """Render a digest or one requested evidence window."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, help="Full evidence JSON path")
    parser.add_argument("--symbol", help="Market symbol; default all symbols")
    parser.add_argument("--interval", default="15m")
    parser.add_argument("--window", choices=(*WINDOW_NAMES, "entrySnapshot", "exitSnapshot"))
    parser.add_argument("--all", action="store_true", help="Return every row in the window")
    parser.add_argument("--last", type=int, default=30, help="Rows for a non-all window")
    args = parser.parse_args()

    try:
        evidence = json.loads(Path(args.evidence).read_text(encoding="utf-8"))
        if not isinstance(evidence, dict):
            raise ValueError("evidence JSON 根节点必须是对象")
        if args.window:
            print(
                render_window(
                    evidence,
                    interval=args.interval,
                    window=args.window,
                    symbol=args.symbol or "",
                    all_rows=args.all,
                    last=args.last,
                )
            )
        else:
            print(render_digest(evidence, evidence_path=Path(args.evidence)))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise SystemExit(f"ERROR: {exc}") from exc


if __name__ == "__main__":
    main()
