#!/usr/bin/env python3
"""Group batch market research into reusable, time-aware tasks."""

from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from market_api import load_config
from trade_review_utils import (
    read_normalized_trades,
    safe_filename,
    write_json_atomic,
    write_text_atomic,
)

SKILL_DIR = Path(__file__).resolve().parents[1]
PLAN_VERSION = 1
ENTRY_LOOKBACK_HOURS = 24


def text_value(value: object) -> str:
    """Convert CSV scalars to trimmed text without preserving NaN."""
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def as_utc(value: object) -> pd.Timestamp:
    """Parse normalized trade time and interpret naive values as UTC."""
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize("UTC")
    return timestamp.tz_convert("UTC")


def iso_utc(value: pd.Timestamp) -> str:
    """Render an aware timestamp in UTC for deterministic plan output."""
    return value.tz_convert("UTC").isoformat()


def read_frontmatter(path: Path) -> dict[str, str]:
    """Read simple key/value Markdown frontmatter without executing content."""
    if not path.is_file():
        return {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    if not lines or lines[0].strip() != "---":
        return {}
    metadata: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, separator, value = line.partition(":")
        if separator:
            metadata[key.strip()] = value.strip().strip("\"'")
    return metadata


def local_day_bounds(day: date, timezone_name: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Return the UTC bounds of one local calendar date."""
    start = pd.Timestamp(datetime.combine(day, time.min), tz=timezone_name)
    end = start + timedelta(days=1)
    return start.tz_convert("UTC"), end.tz_convert("UTC")


def task_id_for(kind: str, research_date: str, symbol: str = "") -> str:
    """Build a stable, filesystem-safe task ID."""
    if kind == "market":
        return f"market-{research_date}"
    return f"asset-{safe_filename(symbol)}-{research_date}"


def new_task(
    kind: str,
    research_date: str,
    symbol: str,
    timezone_name: str,
) -> dict[str, Any]:
    """Create the shared fields for a market or asset research task."""
    task_id = task_id_for(kind, research_date, symbol)
    return {
        "id": task_id,
        "kind": kind,
        "date": research_date,
        "symbol": symbol or None,
        "asset_type": "market" if kind == "market" else "unknown",
        "timezone": timezone_name,
        "window_start": None,
        "window_end": None,
        "trade_ids": [],
        "trades": [],
        "file": f"tasks/{task_id}.md",
        "status": "missing",
    }


def add_assignment(
    task: dict[str, Any],
    assignment: dict[str, Any],
    relevant_start: pd.Timestamp,
    relevant_end: pd.Timestamp,
    research_dir: Path,
) -> None:
    """Add one trade/date assignment and expand the shared search window."""
    trade_id = assignment["trade_id"]
    if trade_id not in task["trade_ids"]:
        task["trade_ids"].append(trade_id)
        task["trades"].append(assignment)
    if task["window_start"] is None or relevant_start.isoformat() < task["window_start"]:
        task["window_start"] = iso_utc(relevant_start)
    if task["window_end"] is None or relevant_end.isoformat() > task["window_end"]:
        task["window_end"] = iso_utc(relevant_end)

    task_file = research_dir / task["file"]
    metadata = read_frontmatter(task_file)
    if metadata.get("status") == "complete":
        task["status"] = "complete"
    elif task_file.is_file():
        task["status"] = "incomplete"


def build_research_plan(
    trades: pd.DataFrame,
    timezone_name: str,
    research_dir: Path,
) -> dict[str, Any]:
    """Group valid trades by local research date and market/asset scope."""
    tasks: dict[str, dict[str, Any]] = {}
    assets: dict[str, dict[str, Any]] = {}
    skipped: list[str] = []
    valid_count = 0

    for _, row in trades.iterrows():
        trade_id = text_value(row.get("trade_id", ""))
        if text_value(row.get("validation_error", "")):
            skipped.append(trade_id)
            continue
        try:
            opened = as_utc(row["open_time"])
            closed = as_utc(row["close_time"])
        except (KeyError, ValueError, TypeError):
            skipped.append(trade_id)
            continue
        if closed < opened:
            skipped.append(trade_id)
            continue

        valid_count += 1
        symbol = text_value(row.get("symbol", "")).upper() or "UNKNOWN"
        entry_search_start = opened - timedelta(hours=ENTRY_LOOKBACK_HOURS)
        assignment = {
            "trade_id": trade_id,
            "symbol": symbol,
            "platform": text_value(row.get("platform", "")),
            "open_time": iso_utc(opened),
            "close_time": iso_utc(closed),
            "entry_search_start": iso_utc(entry_search_start),
        }

        profile_path = research_dir / "assets" / f"{safe_filename(symbol)}.md"
        profile = read_frontmatter(profile_path)
        asset = assets.setdefault(
            symbol,
            {
                "symbol": symbol,
                "trade_ids": [],
                "file": f"assets/{safe_filename(symbol)}.md",
                "status": "missing",
                "asset_type": "unknown",
                "underlying": None,
            },
        )
        if trade_id not in asset["trade_ids"]:
            asset["trade_ids"].append(trade_id)
        if profile:
            if profile.get("status") == "complete":
                asset["status"] = "complete"
            else:
                asset["status"] = "incomplete"
            asset["asset_type"] = profile.get("asset_type", "unknown") or "unknown"
            asset["underlying"] = profile.get("underlying") or None

        first_day = entry_search_start.tz_convert(timezone_name).date()
        last_day = closed.tz_convert(timezone_name).date()
        current_day = first_day
        while current_day <= last_day:
            day_start, day_end = local_day_bounds(current_day, timezone_name)
            relevant_start = max(entry_search_start, day_start)
            relevant_end = min(closed, day_end)
            if relevant_start <= relevant_end:
                research_date = current_day.isoformat()
                keys = [
                    ("market", "", research_date),
                    ("asset", symbol, research_date),
                ]
                for kind, task_symbol, task_date in keys:
                    key = f"{kind}:{task_symbol}:{task_date}"
                    task = tasks.setdefault(
                        key,
                        new_task(kind, task_date, task_symbol, timezone_name),
                    )
                    if kind == "asset":
                        task["asset_type"] = asset["asset_type"]
                    add_assignment(
                        task,
                        assignment,
                        relevant_start,
                        relevant_end,
                        research_dir,
                    )
            current_day += timedelta(days=1)

    ordered_tasks = sorted(
        tasks.values(),
        key=lambda task: (task["date"], task["kind"], task["symbol"] or ""),
    )
    for task in ordered_tasks:
        task["trades"].sort(key=lambda item: (item["open_time"], item["trade_id"]))
        task["trade_ids"] = [item["trade_id"] for item in task["trades"]]
    ordered_assets = [assets[symbol] for symbol in sorted(assets)]
    return {
        "plan_version": PLAN_VERSION,
        "timezone": timezone_name,
        "entry_lookback_hours": ENTRY_LOOKBACK_HOURS,
        "valid_trade_count": valid_count,
        "skipped_trade_ids": skipped,
        "assets": ordered_assets,
        "tasks": ordered_tasks,
    }


def render_plan_markdown(plan: dict[str, Any]) -> str:
    """Render a checklist that makes asset-type ambiguity explicit."""
    lines = [
        "# 批次市场研究计划",
        "",
        f"- 时区：`{plan['timezone']}`",
        f"- 有效交易：{plan['valid_trade_count']}",
        f"- 研究任务：{len(plan['tasks'])}",
        f"- 入场前检索窗口：{plan['entry_lookback_hours']} 小时（必要时扩大至 72 小时）",
        "",
        "## 1. 先识别资产身份",
        "",
        "`*USDT` 不代表一定是加密货币。每个 symbol 只识别一次；无法确认时保持 `unknown`，不要套用代币解锁或链上叙事。",
        "",
    ]
    for asset in plan["assets"]:
        lines.append(
            f"- `{asset['symbol']}`：status={asset['status']}, "
            f"asset_type={asset['asset_type']}, file=`research/{asset['file']}`"
        )

    lines.extend(["", "## 2. 按任务检索并复用", ""])
    for task in plan["tasks"]:
        lines.extend(
            [
                f"### `{task['id']}` [{task['status']}]",
                "",
                f"- 类型：{task['kind']}",
                f"- 相关窗口：{task['window_start']} → {task['window_end']}",
                f"- 交易：{', '.join(task['trade_ids'])}",
                f"- 结果文件：`research/{task['file']}`",
            ]
        )
        if task["kind"] == "market":
            lines.append(
                "- 研究重点：BTC/ETH、宏观事件、全市场流动性与监管；若涉及股票/ETF，补充相关股市、行业和交易时段环境。"
            )
        else:
            lines.append(
                "- 先读取并复用资产身份文件。加密资产才检索项目公告、解锁、上币、漏洞、治理和链上异常；"
                "股票/ETF 检索财报、业绩指引、SEC/交易所文件、公司行动、产品/监管/行业事件及 ETF 机制。"
            )
            lines.append(
                "- 代币化股票/ETF 还需区分底层资产事件与代币平台公告，记录交易时段、溢价/折价、流动性和兑换/抵押限制。"
            )
        lines.extend(
            [
                "",
                "| trade_id | open_time | close_time | entry_search_start |",
                "|---|---|---|---|",
            ]
        )
        for item in task["trades"]:
            lines.append(
                f"| {item['trade_id']} | {item['open_time']} | {item['close_time']} | "
                f"{item['entry_search_start']} |"
            )
        lines.append("")

    lines.extend(
        [
            "## 3. 时点纪律",
            "",
            "共享的是事实，不是交易结论。开仓判断只能使用发布时间不晚于 open_time 的信息；"
            "持仓事件只能解释持仓过程；平仓后信息不得倒推开仓或平仓决策。"
            "每条事实记录标题、来源、发布时间/时区、URL、事件时间和适用 trade IDs。",
            "",
        ]
    )
    return "\n".join(lines)


def write_research_plan(plan: dict[str, Any], research_dir: Path) -> None:
    """Persist plan JSON/Markdown while leaving research notes untouched."""
    write_json_atomic(research_dir / "plan.json", plan)
    write_text_atomic(research_dir / "plan.md", render_plan_markdown(plan))


def main() -> None:
    """Run the offline research planner CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trades", required=True, help="Normalized trades CSV")
    parser.add_argument("--config", default=str(SKILL_DIR / "config.yaml"))
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Batch research directory, normally <batchDir>/research",
    )
    parser.add_argument("--timezone", help="Override config timezone")
    args = parser.parse_args()

    try:
        config = load_config(args.config)
        timezone_name = args.timezone or str(config.get("timezone", "UTC"))
        trades = read_normalized_trades(args.trades)
        research_dir = Path(args.output_dir)
        plan = build_research_plan(trades, timezone_name, research_dir)
        write_research_plan(plan, research_dir)
    except (OSError, ValueError, TypeError) as exc:
        raise SystemExit(f"ERROR: {exc}") from exc

    print(
        f"Research plan: {research_dir / 'plan.md'} "
        f"(trades={plan['valid_trade_count']}, tasks={len(plan['tasks'])}, "
        f"assets={len(plan['assets'])})"
    )


if __name__ == "__main__":
    main()
