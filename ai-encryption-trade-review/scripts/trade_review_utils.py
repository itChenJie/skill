#!/usr/bin/env python3
"""Shared JSON, timestamp, and filename helpers for trade-review scripts."""

from __future__ import annotations

import hashlib
import json
import math
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd


def utc_ms(value: object) -> int:
    """Convert a timezone-aware or UTC-naive normalized timestamp to epoch millis."""
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize("UTC")
    return int(timestamp.tz_convert("UTC").timestamp() * 1000)


def parse_cli_time(value: str) -> int:
    """Parse an epoch-millis argument or an ISO-8601 timestamp as UTC."""
    text = value.strip()
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return utc_ms(pd.Timestamp(text))


def safe_filename(value: object) -> str:
    """Prevent path traversal and avoid collisions between sanitized IDs."""
    raw = str(value)
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._")
    if text == raw and text:
        return text
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    # "~" 不在安全 ID 的允许字符集中，因此该前缀把转义文件名与原始安全 ID 隔离，
    # 避免构造一个本身合法、却恰好等于其他 ID 转义结果的文件名。
    return f"~{text or 'trade'}_{digest}"


def json_safe(value: Any) -> Any:
    """Convert pandas/NumPy values into strict JSON-compatible values."""
    if value is None:
        return None
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, (pd.Timestamp, datetime)):
        if pd.isna(value):
            return None
        timestamp = pd.Timestamp(value)
        if timestamp.tzinfo is None:
            timestamp = timestamp.tz_localize("UTC")
        return timestamp.tz_convert("UTC").isoformat()
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, TypeError):
            pass
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of a file's exact bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_text_atomic(path: Path, text: str) -> None:
    """Write UTF-8 text through a temporary file and atomic replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_name = temporary.name
            temporary.write(text)
        Path(temporary_name).replace(path)
    finally:
        if temporary_name:
            Path(temporary_name).unlink(missing_ok=True)


def write_json_atomic(path: Path, payload: Any) -> None:
    """Write stable UTF-8 JSON without exposing partially written files."""
    text = json.dumps(json_safe(payload), ensure_ascii=False, indent=2)
    write_text_atomic(path, text)


def read_normalized_trades(path: str) -> pd.DataFrame:
    """Read normalized trades without turning literal IDs into numbers."""
    return pd.read_csv(path, encoding="utf-8-sig", dtype={"trade_id": str, "主键ID": str})
