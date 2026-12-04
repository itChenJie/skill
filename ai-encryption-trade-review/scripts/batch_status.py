#!/usr/bin/env python3
"""Summarize local batch completion and extract per-trade conclusions."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from generate_report import load_manifest
from review_batch import (
    DEFAULT_OUTPUT_ROOT,
    ReviewBatchError,
    evidence_path,
    load_batch_state,
    report_path,
    resolve_batch_dir,
)
from trade_review_utils import write_json_atomic, write_text_atomic

STATUS_VERSION = 1
CONCLUSION_HEADING = re.compile(
    r"^(#{2,4})\s*(?:[A-Z][.、]\s*)?(?:\d+[.、]\s*)?"
    r"(?:复盘结论|交易结论|结论)\s*#*\s*$"
)
CONFIDENCE_PATTERN = re.compile(r"置信度|信心水平")


def extract_conclusion(markdown: str) -> tuple[str, bool]:
    """Extract the conclusion section and check for a confidence assessment."""
    lines = markdown.splitlines()
    start: int | None = None
    heading_level = 0
    for index, line in enumerate(lines):
        match = CONCLUSION_HEADING.match(line.strip())
        if match:
            start = index + 1
            heading_level = len(match.group(1))
            break
    if start is None:
        return "", False

    end = len(lines)
    for index in range(start, len(lines)):
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", lines[index].strip())
        if not heading:
            continue
        heading_title = heading.group(2)
        is_source_heading = bool(
            re.search(r"信息来源|资料来源|参考资料|sources?", heading_title, re.IGNORECASE)
        )
        if len(heading.group(1)) <= heading_level or is_source_heading:
            end = index
            break
    conclusion = "\n".join(lines[start:end]).strip()
    complete = bool(conclusion) and bool(CONFIDENCE_PATTERN.search(conclusion))
    return conclusion, complete


def trade_items(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return valid object items while retaining invalid entries for reporting."""
    items = state.get("items")
    if not isinstance(items, list):
        raise ReviewBatchError("batch.json 缺少 items 数组")
    return [item for item in items if isinstance(item, dict)]


def collect_status(batch_dir: Path, state: dict[str, Any]) -> dict[str, Any]:
    """Inspect local reports, evidence, and market manifest without uploading."""
    items = state.get("items")
    if not isinstance(items, list):
        raise ReviewBatchError("batch.json 缺少 items 数组")

    reports_ready = 0
    reports_with_conclusion = 0
    reports_missing: list[str] = []
    reports_empty: list[str] = []
    conclusion_missing: list[str] = []
    conclusion_incomplete: list[str] = []
    reports_unreadable: list[str] = []
    conclusions: dict[str, str] = {}
    symbols: dict[str, str] = {}

    valid_items = trade_items(state)
    for item in valid_items:
        trade_id = str(item.get("trade_id") or "")
        if not trade_id:
            continue
        symbols[trade_id] = str(item.get("symbol") or "")
        path = report_path(batch_dir, trade_id)
        if not path.is_file():
            reports_missing.append(trade_id)
            continue
        try:
            markdown = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            reports_unreadable.append(trade_id)
            continue
        if not markdown.strip():
            reports_empty.append(trade_id)
            continue
        conclusion, complete = extract_conclusion(markdown)
        if conclusion:
            reports_with_conclusion += 1
            conclusions[trade_id] = conclusion
        else:
            conclusion_missing.append(trade_id)
            continue
        if complete:
            reports_ready += 1
        else:
            conclusion_incomplete.append(trade_id)

    missing_evidence: list[str] = []
    empty_evidence: list[str] = []
    for item in valid_items:
        trade_id = str(item.get("trade_id") or "")
        if not trade_id:
            continue
        path = evidence_path(batch_dir, trade_id)
        if not path.is_file():
            missing_evidence.append(trade_id)
        elif path.stat().st_size == 0:
            empty_evidence.append(trade_id)

    try:
        manifest = load_manifest(batch_dir / "cache")
        manifest_error = ""
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        manifest = {}
        manifest_error = str(exc)[:300]

    market_statuses: dict[str, str] = {}
    market_counts: Counter[str] = Counter()
    for item in valid_items:
        trade_id = str(item.get("trade_id") or "")
        if not trade_id:
            continue
        entry = manifest.get(trade_id)
        status = str(entry.get("status") or "missing") if entry else "missing"
        market_statuses[trade_id] = status
        market_counts[status] += 1

    invalid_item_indexes = [
        index for index, item in enumerate(items) if not isinstance(item, dict) or not item.get("trade_id")
    ]
    return {
        "status_version": STATUS_VERSION,
        "batch_id": str(state.get("batch", {}).get("id") or ""),
        "total": len(items),
        "valid_items": len(valid_items) - len(
            [item for item in valid_items if not item.get("trade_id")]
        ),
        "invalid_item_indexes": invalid_item_indexes,
        "reports_ready": reports_ready,
        "reports_with_conclusion": reports_with_conclusion,
        "reports_missing": reports_missing,
        "reports_empty": reports_empty,
        "conclusion_missing": conclusion_missing,
        "conclusion_incomplete": conclusion_incomplete,
        "reports_unreadable": reports_unreadable,
        "missing_evidence": missing_evidence,
        "empty_evidence": empty_evidence,
        "market_status_counts": dict(sorted(market_counts.items())),
        "market_status_by_trade": market_statuses,
        "market_manifest_error": manifest_error,
        "symbols": symbols,
        "conclusions": conclusions,
    }


def render_status_markdown(status: dict[str, Any]) -> str:
    """Render compact completion counters and IDs for model recovery."""
    lines = [
        f"# 批次状态 {status['batch_id']}",
        "",
        f"total: {status['total']}",
        f"reports_ready: {status['reports_ready']}（有结论和置信度）",
        f"reports_with_conclusion: {status['reports_with_conclusion']}",
        f"reports_missing: {format_ids(status['reports_missing'])}",
        f"reports_empty: {format_ids(status['reports_empty'])}",
        f"conclusion_missing: {format_ids(status['conclusion_missing'])}",
        f"conclusion_incomplete: {format_ids(status['conclusion_incomplete'])}",
        f"reports_unreadable: {format_ids(status['reports_unreadable'])}",
        f"missing_evidence: {format_ids(status['missing_evidence'])}",
        f"empty_evidence: {format_ids(status['empty_evidence'])}",
        f"invalid_item_indexes: {status['invalid_item_indexes']}",
        f"market_status_counts: {status['market_status_counts']}",
    ]
    if status["market_manifest_error"]:
        lines.append(f"market_manifest_error: {status['market_manifest_error']}")
    lines.extend(
        [
            "",
            "恢复时只补做未完成报告；已有完整结论的报告不要重复生成。",
            "总结优先读取 report_conclusions.md，只有结论缺失或需要细节时才读完整报告。",
            "",
        ]
    )
    return "\n".join(lines)


def format_ids(trade_ids: list[str]) -> str:
    """Format compact ID lists without hiding whether any are outstanding."""
    return ", ".join(trade_ids) if trade_ids else "无"


def render_conclusions_markdown(status: dict[str, Any]) -> str:
    """Render only conclusion sections for batch-level synthesis."""
    lines = [f"# 报告结论摘录 {status['batch_id']}", ""]
    for trade_id, conclusion in status["conclusions"].items():
        symbol = status["symbols"].get(trade_id, "")
        lines.extend([f"## trade_id={trade_id} {symbol}".rstrip(), "", conclusion, ""])
    pending = {
        "报告缺失": status["reports_missing"],
        "报告为空": status["reports_empty"],
        "缺少结论章节": status["conclusion_missing"],
        "结论不完整": status["conclusion_incomplete"],
        "报告不可读": status["reports_unreadable"],
    }
    lines.extend(["## 未完成报告", ""])
    for label, trade_ids in pending.items():
        lines.append(f"- {label}: {format_ids(trade_ids)}")
    lines.append("")
    return "\n".join(lines)


def write_status(batch_dir: Path, status: dict[str, Any]) -> None:
    """Atomically persist status data and model-facing Markdown."""
    serializable = {key: value for key, value in status.items() if key != "conclusions"}
    write_json_atomic(batch_dir / "status.json", serializable)
    write_text_atomic(batch_dir / "status.md", render_status_markdown(status))
    write_text_atomic(
        batch_dir / "report_conclusions.md",
        render_conclusions_markdown(status),
    )


def main(argv: list[str] | None = None) -> int:
    """Run the batch status CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-id")
    parser.add_argument("--batch-dir")
    parser.add_argument("--output-root", default=str(DEFAULT_OUTPUT_ROOT))
    args = parser.parse_args(argv)
    try:
        batch_dir = resolve_batch_dir(
            args.output_root,
            batch_id=args.batch_id,
            batch_dir=args.batch_dir,
        )
        batch_id, state = load_batch_state(batch_dir)
        status = collect_status(batch_dir, state)
        status["batch_id"] = batch_id
        write_status(batch_dir, status)
        print(render_status_markdown(status))
        print(f"status_json={batch_dir / 'status.json'}")
        print(f"conclusions={batch_dir / 'report_conclusions.md'}")
        return 0
    except (OSError, ValueError, ReviewBatchError) as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
