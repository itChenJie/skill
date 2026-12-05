#!/usr/bin/env python3
"""Prepare server review batches and write AI reports, failures, and summaries back."""

from __future__ import annotations

import argparse
import csv
import json
import shlex
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from evidence_projection import project_evidence
from market_api import MarketApiClient, MarketApiError, load_config
from parse_trades import normalize_header
from review_errors import ReviewBatchError
from review_scope import (
    build_create_request,
    resolve_review_scope,
    review_config_from_create_request,
)
from trade_review_utils import safe_filename, sha256_file

SKILL_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_ROOT = SKILL_DIR / "data" / "output" / "batches"
SKILL_VERSION = "ai-encryption-trade-review"
PROMPT_VERSION = "trade_review_v1"
EXPORT_COLUMN_COUNT = 14
MAX_ERROR_MESSAGE_CHARS = 2000

DEFAULT_EXPORT_HEADERS = [
    "主键ID",
    "账户",
    "平台",
    "币种",
    "方向",
    "开仓时间",
    "平仓时间",
    "开仓均价",
    "平仓均价",
    "最大持仓量",
    "已平仓数量",
    "已实现盈亏",
    "ROI",
    "杠杆",
]

PRIMARY_KEY_HEADERS = (
    "主键id",
    "交易id",
    "订单id",
    "positionroundid",
    "tradeid",
    "positionid",
)


@dataclass(frozen=True)
class ExportData:
    """Raw 14-column export values plus review-ID mappings."""

    headers: list[str]
    values: list[list[Any]]
    items: list[dict[str, Any]]


class ReviewBatchClient(MarketApiClient):
    """Trading-monitor client for Skill review-batch endpoints."""

    @staticmethod
    def _batch_path(batch_id: str) -> str:
        return f"/skill/review-batches/{quote(str(batch_id), safe='')}"

    @staticmethod
    def _review_path(batch_id: str, review_id: str, suffix: str = "") -> str:
        base = (
            f"/skill/review-batches/{quote(str(batch_id), safe='')}"
            f"/reviews/{quote(str(review_id), safe='')}"
        )
        return f"{base}{suffix}"

    def _data(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body = self.request_json(method, path, params=params, json_body=json_body)
        data = body.get("data")
        if not isinstance(data, dict):
            raise ReviewBatchError(f"响应 data 必须是对象: {method} {path}")
        return data

    def create_batch(
        self, run_key: str, review_config: dict[str, Any]
    ) -> dict[str, Any]:
        request = build_create_request(review_config, run_key)
        return self._data("POST", "/skill/review-batches", json_body=request)

    def get_batch(self, batch_id: str) -> dict[str, Any]:
        return self._data("GET", self._batch_path(batch_id))

    def list_reviews(self, batch_id: str, page: int, size: int) -> dict[str, Any]:
        return self._data(
            "GET",
            f"{self._batch_path(batch_id)}/reviews",
            params={"page": page, "size": size},
        )

    def publish_ai(
        self,
        batch_id: str,
        review_id: str,
        report_markdown: str,
        evidence: dict[str, Any],
    ) -> None:
        request = {
            "aiReportMarkdown": report_markdown,
            "evidence": evidence,
            "skillVersion": SKILL_VERSION,
            "promptVersion": PROMPT_VERSION,
        }
        self.request_json(
            "PUT",
            self._review_path(batch_id, review_id, "/ai"),
            json_body=request,
        )

    def mark_failure(self, batch_id: str, review_id: str, error_message: str) -> None:
        self.request_json(
            "POST",
            self._review_path(batch_id, review_id, "/failure"),
            json_body={"errorMessage": error_message},
        )

    def publish_summary(self, batch_id: str, summary_markdown: str) -> None:
        self.request_json(
            "PUT",
            f"{self._batch_path(batch_id)}/summary",
            json_body={"summaryMarkdown": summary_markdown},
        )


def new_run_key() -> str:
    """Create a unique, non-secret idempotency key for one review selection."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"skill-{timestamp}-{uuid.uuid4().hex[:12]}"


def redact_json(value: Any, secret: str) -> Any:
    """Return a copy with the configured token removed from every JSON string."""
    if isinstance(value, str):
        return value.replace(secret, "[REDACTED]") if secret else value
    if isinstance(value, dict):
        return {key: redact_json(item, secret) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_json(item, secret) for item in value]
    return value


def write_json(path: Path, payload: Any, secret: str = "") -> None:
    """Write stable UTF-8 JSON without leaking the API token into local state."""
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_payload = redact_json(payload, secret)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(safe_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(path)


def read_json_object(path: Path) -> dict[str, Any]:
    """Read a required JSON object from local batch state."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ReviewBatchError(f"JSON 根节点必须是对象: {path}")
    return payload


def required_text(value: Any, field: str) -> str:
    """Require a non-empty scalar ID and render it without numeric formatting."""
    if value is None or isinstance(value, (dict, list)):
        raise ReviewBatchError(f"缺少有效的 {field}")
    text = str(value)
    if not text.strip():
        raise ReviewBatchError(f"缺少有效的 {field}")
    return text


def primary_key_index(headers: list[str]) -> int:
    """Locate the exported position-round primary key column."""
    lookup = {normalize_header(header): index for index, header in enumerate(headers)}
    for candidate in PRIMARY_KEY_HEADERS:
        if candidate in lookup:
            return lookup[candidate]
    for index, header in enumerate(headers):
        if "主键" in header:
            return index
    raise ReviewBatchError("exportHeaders 中找不到主键ID列")


def build_export_data(records: list[dict[str, Any]]) -> ExportData:
    """Validate fixed 14-column exports and map every review to its trade ID."""
    if not records:
        return ExportData(list(DEFAULT_EXPORT_HEADERS), [], [])

    first_headers = records[0].get("exportHeaders")
    if not isinstance(first_headers, list) or len(first_headers) != EXPORT_COLUMN_COUNT:
        raise ReviewBatchError("每条 review 的 exportHeaders 必须恰好为 14 列")
    if not all(isinstance(header, str) and header for header in first_headers):
        raise ReviewBatchError("exportHeaders 必须是非空字符串数组")

    key_index = primary_key_index(first_headers)
    items: list[dict[str, Any]] = []
    values: list[list[Any]] = []
    seen_review_ids: set[str] = set()
    seen_trade_ids: set[str] = set()

    for record in records:
        headers = record.get("exportHeaders")
        row = record.get("exportValues")
        if headers != first_headers:
            raise ReviewBatchError("同一批次的 exportHeaders 不一致")
        if not isinstance(row, list) or len(row) != EXPORT_COLUMN_COUNT:
            raise ReviewBatchError("每条 review 的 exportValues 必须恰好为 14 列")

        review_id = required_text(record.get("reviewId"), "reviewId")
        trade_id = required_text(row[key_index], "exportValues 主键ID")
        if review_id in seen_review_ids:
            raise ReviewBatchError(f"分页结果出现重复 reviewId: {review_id}")
        if trade_id in seen_trade_ids:
            raise ReviewBatchError(f"导出主键ID重复: {trade_id}")
        seen_review_ids.add(review_id)
        seen_trade_ids.add(trade_id)
        items.append(
            {
                "reviewId": review_id,
                "trade_id": trade_id,
                "exportPrimaryKey": trade_id,
                "status": record.get("status"),
                "errorMessage": record.get("errorMessage"),
                "aiUpdatedTime": record.get("aiUpdatedTime"),
            }
        )
        values.append(list(row))

    return ExportData(list(first_headers), values, items)


def write_trades_csv(path: Path, export: ExportData) -> None:
    """Write server export strings directly, without pandas or numeric conversion."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(export.headers)
        writer.writerows(export.values)


def normalize_batch(batch: dict[str, Any]) -> dict[str, Any]:
    """Copy batch data and normalize its ID to the API's string representation."""
    normalized = dict(batch)
    normalized["id"] = required_text(batch.get("id"), "batch id")
    return normalized


def batch_directory(output_root: Path, batch_id: str) -> Path:
    """Map a server batch ID to a path-traversal-safe local directory."""
    return Path(output_root) / safe_filename(batch_id)


def make_state(
    run_key: str,
    batch: dict[str, Any],
    export: ExportData,
    *,
    total: int,
    page_size: int,
    pages: int,
    complete: bool,
) -> dict[str, Any]:
    """Construct the persisted recovery and review-ID mapping state."""
    return {
        "version": 1,
        "runKey": run_key,
        "batch": batch,
        "pagination": {
            "total": total,
            "pageSize": page_size,
            "pages": pages,
            "fetched": len(export.items),
            "complete": complete,
        },
        "items": export.items,
    }


def fetch_all_reviews(
    client: ReviewBatchClient,
    batch_id: str,
    page_size: int,
    progress: Callable[[list[dict[str, Any]], int, int], None] | None = None,
) -> list[dict[str, Any]]:
    """Read all pages of the fixed review batch and verify the declared total."""
    if page_size <= 0:
        raise ReviewBatchError("review.page_size 必须是正整数")

    records: list[dict[str, Any]] = []
    seen_review_ids: set[str] = set()
    total: int | None = None
    page = 1
    pages = 0

    while True:
        data = client.list_reviews(batch_id, page, page_size)
        try:
            page_total = int(data["total"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ReviewBatchError("review page 缺少有效的 total") from exc
        page_records = data.get("records")
        if not isinstance(page_records, list):
            raise ReviewBatchError("review page records 必须是数组")
        if total is None:
            total = page_total
        elif page_total != total:
            raise ReviewBatchError("分页期间 total 发生变化，无法保证固定批次")
        if page_total < 0:
            raise ReviewBatchError("review total 不能为负数")

        for raw_record in page_records:
            if not isinstance(raw_record, dict):
                raise ReviewBatchError("review records 的每一项必须是对象")
            review_id = required_text(raw_record.get("reviewId"), "reviewId")
            if review_id in seen_review_ids:
                raise ReviewBatchError(f"分页结果出现重复 reviewId: {review_id}")
            seen_review_ids.add(review_id)
            records.append(raw_record)
        pages += 1

        if progress is not None:
            progress(records, total, pages)
        if len(records) > total:
            raise ReviewBatchError("分页返回记录数超过 total")
        if not page_records and len(records) < total:
            raise ReviewBatchError("分页提前返回空页，批次未拉取完整")
        if len(records) >= total:
            break
        page += 1

    if total is None or len(records) != total:
        raise ReviewBatchError("分页拉取数量与 total 不一致")
    return records


def prepare_batch(
    config: dict[str, Any],
    output_root: str | Path,
    client: ReviewBatchClient,
    *,
    resume_batch: str | None = None,
    new_run: bool = False,
    scope_json: str | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Create or resume a batch, pull every page, and persist raw CSV and mappings."""
    if resume_batch and new_run:
        raise ReviewBatchError("--resume-batch 与 --new-run 不能同时使用")
    if resume_batch and scope_json is not None:
        raise ReviewBatchError("--resume-batch 不能与 --scope-json 同时使用")
    review_config = config.get("review", {})
    if not isinstance(review_config, dict):
        raise ReviewBatchError("config.review 必须是映射")
    page_size = int(review_config.get("page_size", 50))
    if page_size <= 0:
        raise ReviewBatchError("review.page_size 必须是正整数")

    root = Path(output_root)
    root.mkdir(parents=True, exist_ok=True)
    pending_path = root / "pending-run.json"
    run_key: str
    batch: dict[str, Any]

    if resume_batch:
        target_dir = batch_directory(root, resume_batch)
        state_path = target_dir / "batch.json"
        if state_path.is_file():
            state = read_json_object(state_path)
            batch = normalize_batch(state.get("batch", {}))
            run_key = str(state.get("runKey") or batch.get("runKey") or "")
        else:
            batch = normalize_batch(client.get_batch(resume_batch))
            run_key = str(batch.get("runKey") or "")
    elif not new_run and pending_path.is_file():
        pending = read_json_object(pending_path)
        pending_request = pending.get("request")
        if not isinstance(pending_request, dict):
            raise ReviewBatchError("pending-run.json 缺少 request；请使用 --new-run")

        if scope_json is None:
            review_config = review_config_from_create_request(
                pending_request, review_config
            )
        else:
            review_config = resolve_review_scope(review_config, scope_json)
        request = build_create_request(review_config, "")
        pending_filters = {
            key: value for key, value in pending_request.items() if key != "runKey"
        }
        new_filters = {key: value for key, value in request.items() if key != "runKey"}
        if pending_filters != new_filters:
            raise ReviewBatchError(
                "当前 review 筛选与未完成 runKey 不同；请恢复原筛选，"
                "或使用 --new-run 创建新批次"
            )
        run_key = required_text(pending.get("runKey"), "pending runKey")
        batch = normalize_batch(client.create_batch(run_key, review_config))
    else:
        review_config = resolve_review_scope(review_config, scope_json)
        run_key = new_run_key()
        pending = {
            "runKey": run_key,
            "request": build_create_request(review_config, run_key),
        }
        write_json(pending_path, pending, client.token)
        batch = normalize_batch(client.create_batch(run_key, review_config))

    batch_id = batch["id"]
    target_dir = batch_directory(root, batch_id)
    for directory in (
        target_dir / "cache",
        target_dir / "evidence",
        target_dir / "reports",
    ):
        directory.mkdir(parents=True, exist_ok=True)
    summary_path = target_dir / "summary.md"
    summary_path.touch(exist_ok=True)
    state_path = target_dir / "batch.json"

    if not state_path.is_file():
        initial = make_state(
            run_key,
            batch,
            build_export_data([]),
            total=int(batch.get("totalCount") or 0),
            page_size=page_size,
            pages=0,
            complete=False,
        )
        write_json(state_path, initial, client.token)

    def save_progress(current: list[dict[str, Any]], total: int, pages: int) -> None:
        export = build_export_data(current)
        progress_state = make_state(
            run_key,
            batch,
            export,
            total=total,
            page_size=page_size,
            pages=pages,
            complete=False,
        )
        write_json(state_path, progress_state, client.token)

    records = fetch_all_reviews(client, batch_id, page_size, save_progress)
    export = build_export_data(records)
    write_trades_csv(target_dir / "trades.csv", export)
    final_state = make_state(
        run_key,
        batch,
        export,
        total=len(records),
        page_size=page_size,
        pages=(len(records) + page_size - 1) // page_size if records else 0,
        complete=True,
    )
    write_json(state_path, final_state, client.token)
    if pending_path.is_file():
        pending_data = read_json_object(pending_path)
        if pending_data.get("runKey") == run_key:
            pending_path.unlink()
    return target_dir, final_state


def resolve_batch_dir(
    output_root: str | Path,
    *,
    batch_id: str | None = None,
    batch_dir: str | Path | None = None,
) -> Path:
    """Select an explicit batch directory or require a unique local batch."""
    if batch_dir is not None:
        return Path(batch_dir)
    root = Path(output_root)
    if batch_id:
        return batch_directory(root, batch_id)
    candidates = sorted(path.parent for path in root.glob("*/batch.json"))
    if not candidates:
        raise ReviewBatchError(f"未找到本地 batch.json: {root}")
    if len(candidates) > 1:
        raise ReviewBatchError("存在多个本地批次，请用 --batch-id 或 --batch-dir 指定")
    return candidates[0]


def load_batch_state(batch_dir: Path) -> tuple[str, dict[str, Any]]:
    """Load and validate the batch ID and items needed by write commands."""
    state = read_json_object(batch_dir / "batch.json")
    batch = normalize_batch(state.get("batch", {}))
    return batch["id"], state


def find_item(state: dict[str, Any], trade_id: str) -> dict[str, Any]:
    """Find one review mapping by its exact exported primary key."""
    items = state.get("items")
    if not isinstance(items, list):
        raise ReviewBatchError("batch.json 缺少 items 数组")
    for item in items:
        if isinstance(item, dict) and item.get("trade_id") == trade_id:
            return item
    raise ReviewBatchError(f"batch.json 中找不到 trade_id={trade_id}")


def report_path(batch_dir: Path, trade_id: str) -> Path:
    """Return the deterministic Markdown path for a trade."""
    return batch_dir / "reports" / f"{safe_filename(trade_id)}.md"


def evidence_path(batch_dir: Path, trade_id: str) -> Path:
    """Return the deterministic evidence JSON path for a trade."""
    return batch_dir / "evidence" / f"{safe_filename(trade_id)}.json"


def load_report_and_evidence(
    batch_dir: Path, item: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """Read and validate one report and its trade-matching evidence object."""
    trade_id = required_text(item.get("trade_id"), "trade_id")
    report_file = report_path(batch_dir, trade_id)
    evidence_file = evidence_path(batch_dir, trade_id)
    report_markdown = report_file.read_text(encoding="utf-8")
    if not report_markdown.strip():
        raise ReviewBatchError(f"报告为空: {report_file}")

    evidence = read_json_object(evidence_file)
    trade = evidence.get("trade")
    if not isinstance(trade, dict):
        raise ReviewBatchError("evidence.trade 必须是对象")
    evidence_trade_id = trade.get("trade_id")
    if not isinstance(evidence_trade_id, str) or evidence_trade_id != trade_id:
        raise ReviewBatchError(
            f"evidence.trade.trade_id 必须与导出主键一致: expected={trade_id}"
        )
    export_primary_key = item.get("exportPrimaryKey", trade_id)
    if export_primary_key != trade_id:
        raise ReviewBatchError("batch.json 中的 trade_id 与 exportPrimaryKey 不一致")
    return report_markdown, evidence


def publish_one(
    client: ReviewBatchClient,
    batch_id: str,
    batch_dir: Path,
    item: dict[str, Any],
) -> str:
    """Publish one existing report and return its review ID."""
    review_id = required_text(item.get("reviewId"), "reviewId")
    report_markdown, evidence = load_report_and_evidence(batch_dir, item)
    trade_id = required_text(item.get("trade_id"), "trade_id")
    original_evidence_sha256 = sha256_file(evidence_path(batch_dir, trade_id))
    compact_evidence = project_evidence(evidence, original_evidence_sha256)
    client.publish_ai(batch_id, review_id, report_markdown, compact_evidence)
    return review_id


def publish_all(
    client: ReviewBatchClient, batch_id: str, batch_dir: Path, state: dict[str, Any]
) -> dict[str, list[Any]]:
    """Publish every locally present report, continuing after individual failures."""
    results: dict[str, list[Any]] = {"published": [], "failed": [], "skipped": []}
    items = state.get("items")
    if not isinstance(items, list):
        raise ReviewBatchError("batch.json 缺少 items 数组")

    for raw_item in items:
        if not isinstance(raw_item, dict):
            results["failed"].append({"trade_id": None, "error": "item 必须是对象"})
            continue
        trade_id = str(raw_item.get("trade_id") or "")
        if not report_path(batch_dir, trade_id).is_file():
            results["skipped"].append(trade_id)
            continue
        try:
            review_id = publish_one(client, batch_id, batch_dir, raw_item)
        except (MarketApiError, ReviewBatchError, OSError, ValueError) as exc:
            results["failed"].append(
                {"trade_id": trade_id, "error": client.redact(exc)}
            )
        else:
            results["published"].append({"trade_id": trade_id, "reviewId": review_id})
    return results


def truncate_error_message(message: str, secret: str = "") -> str:
    """Redact the token and bound the failure message before upload."""
    safe_message = message.replace(secret, "[REDACTED]") if secret else message
    return safe_message[:MAX_ERROR_MESSAGE_CHARS]


def next_commands(batch_id: str, batch_dir: Path, timezone_name: str) -> list[str]:
    """Build copyable next-step commands using actual batch paths."""
    trades = shlex.quote(str(batch_dir / "trades.csv"))
    normalized = shlex.quote(str(batch_dir / "trades.normalized.csv"))
    cache = shlex.quote(str(batch_dir / "cache"))
    evidence = shlex.quote(str(batch_dir / "evidence"))
    research = shlex.quote(str(batch_dir / "research"))
    batch = shlex.quote(batch_id)
    return [
        f"python scripts/parse_trades.py --input {trades} --output {normalized} "
        f"--timezone {shlex.quote(timezone_name)}",
        f"python scripts/research_plan.py --trades {normalized} --config config.yaml "
        f"--output-dir {research}",
        f"python scripts/fetch_klines.py --trades {normalized} --config config.yaml "
        f"--output-dir {cache}",
        f"python scripts/generate_report.py --trades {normalized} --cache-dir {cache} "
        f"--output-dir {evidence}",
        f"python scripts/batch_status.py --batch-id {batch}",
        f"python scripts/review_batch.py publish --batch-id {batch} --all",
        f"python scripts/review_batch.py summary --batch-id {batch}",
    ]


def build_parser() -> argparse.ArgumentParser:
    """Define the prepare/publish/failure/summary command-line interface."""
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare", help="create or resume a review batch")
    prepare.add_argument("--config", default=str(SKILL_DIR / "config.yaml"))
    prepare.add_argument("--output-root", default=str(DEFAULT_OUTPUT_ROOT))
    prepare.add_argument("--resume-batch")
    prepare.add_argument("--new-run", action="store_true")
    prepare.add_argument(
        "--scope-json",
        help=(
            "Complete conversational review scope as JSON; replaces review filters. "
            "Requires time_range.all_history=true or time_range.start/end."
        ),
    )

    publish = subparsers.add_parser(
        "publish", help="publish one or all local AI reports"
    )
    publish.add_argument("--config", default=str(SKILL_DIR / "config.yaml"))
    publish.add_argument("--output-root", default=str(DEFAULT_OUTPUT_ROOT))
    publish.add_argument("--batch-id")
    publish.add_argument("--batch-dir")
    target = publish.add_mutually_exclusive_group(required=True)
    target.add_argument("--trade-id")
    target.add_argument("--all", action="store_true")

    failure = subparsers.add_parser("failure", help="record one trade review failure")
    failure.add_argument("--config", default=str(SKILL_DIR / "config.yaml"))
    failure.add_argument("--output-root", default=str(DEFAULT_OUTPUT_ROOT))
    failure.add_argument("--batch-id")
    failure.add_argument("--batch-dir")
    failure.add_argument("--trade-id", required=True)
    failure.add_argument("--message", required=True)

    summary = subparsers.add_parser("summary", help="publish the batch summary.md")
    summary.add_argument("--config", default=str(SKILL_DIR / "config.yaml"))
    summary.add_argument("--output-root", default=str(DEFAULT_OUTPUT_ROOT))
    summary.add_argument("--batch-id")
    summary.add_argument("--batch-dir")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run a batch command and return a non-zero status on complete failure."""
    args = build_parser().parse_args(argv)
    client: ReviewBatchClient | None = None
    try:
        config = load_config(args.config)
        client = ReviewBatchClient(config)
        if args.command == "prepare":
            batch_dir, state = prepare_batch(
                config,
                args.output_root,
                client,
                resume_batch=args.resume_batch,
                new_run=args.new_run,
                scope_json=args.scope_json,
            )
            batch_id = state["batch"]["id"]
            total = state["pagination"]["total"]
            print(f"Batch directory: {batch_dir}")
            print(
                f"Batch ID: {batch_id}; total: {total}; mapped: {len(state['items'])}"
            )
            print("Next commands:")
            for command in next_commands(
                batch_id, batch_dir, str(config.get("timezone", "Asia/Shanghai"))
            ):
                print(f"  {command}")
            return 0

        batch_dir = resolve_batch_dir(
            args.output_root, batch_id=args.batch_id, batch_dir=args.batch_dir
        )
        batch_id, state = load_batch_state(batch_dir)
        if args.command == "publish":
            if args.all:
                results = publish_all(client, batch_id, batch_dir, state)
                for failure_item in results["failed"]:
                    print(
                        f"FAIL trade_id={failure_item['trade_id']}: {failure_item['error']}",
                        file=sys.stderr,
                    )
                print(
                    f"Published: {len(results['published'])}; "
                    f"failed: {len(results['failed'])}; "
                    f"skipped without report: {len(results['skipped'])}"
                )
                return 1 if results["failed"] else 0

            item = find_item(state, args.trade_id)
            review_id = publish_one(client, batch_id, batch_dir, item)
            print(f"Published trade_id={args.trade_id}, reviewId={review_id}")
            return 0

        if args.command == "failure":
            item = find_item(state, args.trade_id)
            review_id = required_text(item.get("reviewId"), "reviewId")
            message = truncate_error_message(args.message, client.token)
            client.mark_failure(batch_id, review_id, message)
            print(
                f"Recorded failure for trade_id={args.trade_id}, reviewId={review_id}"
            )
            return 0

        summary_file = batch_dir / "summary.md"
        markdown = summary_file.read_text(encoding="utf-8")
        if not markdown.strip():
            raise ReviewBatchError(f"总结为空: {summary_file}")
        client.publish_summary(batch_id, markdown)
        print(f"Published summary for batch {batch_id}")
        return 0
    except (
        MarketApiError,
        ReviewBatchError,
        OSError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        message = client.redact(exc) if client is not None else str(exc)
        print(f"ERROR: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
