#!/usr/bin/env python3
"""Conversational review-scope parsing and API request mapping."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from review_errors import ReviewBatchError

FILTER_FIELDS = {
    "account_id": "accountId",
    "symbol": "symbol",
    "direction": "direction",
    "opened_start_time": "openedStartTime",
    "opened_end_time": "openedEndTime",
    "closed_start_time": "closedStartTime",
    "closed_end_time": "closedEndTime",
    "limit": "limit",
}

TIME_RANGE_FIELDS = {
    "opened": ("opened_start_time", "opened_end_time"),
    "closed": ("closed_start_time", "closed_end_time"),
}
SCOPE_OPTIONAL_FIELDS = ("account_id", "symbol", "direction", "limit")
MISSING_TIME_RANGE_MESSAGE = (
    "缺少必填的复盘时间范围。请提供开始/结束时间及时间口径"
    "（closed 默认，或 opened），或由用户明确选择“全部历史”；"
    "信息补全前不能创建新批次。"
)


def _parse_scope_json(scope_json: str) -> dict[str, Any]:
    """Parse and reject unknown conversational scope JSON fields."""
    try:
        scope = json.loads(scope_json)
    except json.JSONDecodeError as exc:
        raise ReviewBatchError("--scope-json 必须是合法 JSON") from exc
    if not isinstance(scope, dict):
        raise ReviewBatchError("--scope-json 根节点必须是对象")
    allowed = {"time_range", *SCOPE_OPTIONAL_FIELDS}
    unknown = sorted(set(scope) - allowed)
    if unknown:
        raise ReviewBatchError(f"不支持的复盘筛选字段: {', '.join(unknown)}")
    return scope


def _normalize_optional_filters(review_config: dict[str, Any]) -> None:
    """Normalize account/symbol/direction/limit without mutating the caller."""
    account_id = review_config.get("account_id")
    if isinstance(account_id, (dict, list, bool)):
        raise ReviewBatchError("account_id 必须是标量或 null")
    review_config["account_id"] = (
        str(account_id).strip() if account_id is not None else None
    ) or None

    symbol = review_config.get("symbol")
    if isinstance(symbol, (dict, list, bool)):
        raise ReviewBatchError("symbol 必须是字符串或 null")
    review_config["symbol"] = (
        str(symbol).strip().upper() if symbol is not None else None
    ) or None

    direction = review_config.get("direction")
    if direction is not None:
        if not isinstance(direction, str):
            raise ReviewBatchError("direction 必须是 LONG、SHORT 或 null")
        direction = direction.strip().upper() or None
    if direction not in (None, "LONG", "SHORT"):
        raise ReviewBatchError("direction 仅支持 LONG、SHORT 或 null")
    review_config["direction"] = direction

    limit = review_config.get("limit")
    if isinstance(limit, float) and not limit.is_integer():
        raise ReviewBatchError("limit 必须是 1-10000 的整数或 null")
    if limit is not None and not isinstance(limit, bool):
        try:
            limit = int(limit)
        except (TypeError, ValueError) as exc:
            raise ReviewBatchError("limit 必须是 1-10000 的整数或 null") from exc
    if limit is not None and (isinstance(limit, bool) or not 1 <= limit <= 10_000):
        raise ReviewBatchError("limit 必须是 1-10000 的整数或 null")
    review_config["limit"] = limit


def _parse_time_bound(value: Any, field: str) -> tuple[str, datetime]:
    """Require an explicit timezone so relative ranges cannot be ambiguous."""
    if isinstance(value, (datetime, date)):
        text = value.isoformat()
    elif isinstance(value, str) and value.strip():
        text = value.strip()
    else:
        raise ReviewBatchError(f"{field} 是必填时间")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReviewBatchError(f"{field} 必须是 ISO-8601 时间") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ReviewBatchError(f"{field} 必须包含时区，例如 +08:00")
    return text, parsed


def _clear_time_fields(review_config: dict[str, Any]) -> None:
    for fields in TIME_RANGE_FIELDS.values():
        for name in fields:
            review_config[name] = None


def _apply_time_range(
    review_config: dict[str, Any], time_range: dict[str, Any]
) -> None:
    """Translate the conversational time range into the four API boundaries."""
    allowed = {"all_history", "field", "start", "end"}
    unknown = sorted(set(time_range) - allowed)
    if unknown:
        raise ReviewBatchError(f"不支持的 time_range 字段: {', '.join(unknown)}")
    all_history = time_range.get("all_history", False)
    if not isinstance(all_history, bool):
        raise ReviewBatchError("time_range.all_history 必须是布尔值")

    _clear_time_fields(review_config)
    if all_history:
        if any(time_range.get(name) is not None for name in ("field", "start", "end")):
            raise ReviewBatchError("all_history=true 不能同时指定 field/start/end")
        return

    field = time_range.get("field", "closed")
    if not isinstance(field, str) or field not in TIME_RANGE_FIELDS:
        raise ReviewBatchError("time_range.field 仅支持 closed 或 opened")
    start_text, start = _parse_time_bound(time_range.get("start"), "time_range.start")
    end_text, end = _parse_time_bound(time_range.get("end"), "time_range.end")
    if start > end:
        raise ReviewBatchError("time_range.start 不能晚于 end")
    start_field, end_field = TIME_RANGE_FIELDS[field]
    review_config[start_field] = start_text
    review_config[end_field] = end_text


def _apply_legacy_time_ranges(review_config: dict[str, Any]) -> None:
    """Validate complete static ranges from config.yaml for backward compatibility."""
    has_range = False
    for field, (start_field, end_field) in TIME_RANGE_FIELDS.items():
        start_value = review_config.get(start_field)
        end_value = review_config.get(end_field)
        if start_value is None and end_value is None:
            continue
        has_range = True
        if start_value is None or end_value is None:
            raise ReviewBatchError(f"review.{field} 时间范围必须同时设置开始和结束时间")
        start_text, start = _parse_time_bound(start_value, f"review.{start_field}")
        end_text, end = _parse_time_bound(end_value, f"review.{end_field}")
        if start > end:
            raise ReviewBatchError(f"review.{field} 开始时间不能晚于结束时间")
        review_config[start_field] = start_text
        review_config[end_field] = end_text

    if not has_range:
        raise ReviewBatchError(MISSING_TIME_RANGE_MESSAGE)


def resolve_review_scope(
    review_config: dict[str, Any], scope_json: str | None = None
) -> dict[str, Any]:
    """Resolve conversational filters and enforce the required time scope."""
    if not isinstance(review_config, dict):
        raise ReviewBatchError("config.review 必须是映射")
    resolved = dict(review_config)

    if scope_json is not None:
        scope = _parse_scope_json(scope_json)
        for name in SCOPE_OPTIONAL_FIELDS:
            resolved[name] = scope.get(name)
        resolved["time_range"] = scope.get("time_range")
        _clear_time_fields(resolved)

    _normalize_optional_filters(resolved)
    time_range = resolved.get("time_range")
    if time_range is not None:
        if not isinstance(time_range, dict):
            raise ReviewBatchError("review.time_range 必须是映射或 null")
        _apply_time_range(resolved, time_range)
    else:
        _apply_legacy_time_ranges(resolved)
    return resolved


def review_config_from_create_request(
    request: dict[str, Any], base_config: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Restore filters from a persisted pending-run camelCase request."""
    if not isinstance(request, dict):
        raise ReviewBatchError("pending-run.json 的 request 必须是对象")
    resolved = dict(base_config or {})
    for source, target in FILTER_FIELDS.items():
        resolved[source] = request.get(target)
    resolved["time_range"] = None
    return resolved


def build_create_request(review_config: dict[str, Any], run_key: str) -> dict[str, Any]:
    """Map YAML snake_case filters to the API's camelCase request contract."""
    if not isinstance(review_config, dict):
        raise ReviewBatchError("config.review 必须是映射")
    request: dict[str, Any] = {"runKey": run_key}
    for source, target in FILTER_FIELDS.items():
        value = review_config.get(source)
        if source == "account_id" and value is not None:
            value = str(value)
        elif isinstance(value, (datetime, date)):
            value = value.isoformat()
        request[target] = value
    return request
