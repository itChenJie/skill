#!/usr/bin/env python3
"""Project full local evidence into an upload-safe copy without OHLC windows."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

EVIDENCE_COMPACTION_VERSION = 1
HASH_ALGORITHM = "sha256-file-bytes"
CANDLE_WINDOW_FIELDS = (
    "entrySnapshot",
    "exitSnapshot",
    "entryEventCandle",
    "exitEventCandle",
    "preEntry",
    "during",
    "postExit",
)
CANDLE_FIELD_ALIASES = {
    "entrySnapshot": ("entrySnapshot", "entry_snapshot"),
    "exitSnapshot": ("exitSnapshot", "exit_snapshot"),
    "entryEventCandle": ("entryEventCandle", "entry_event_candle"),
    "exitEventCandle": ("exitEventCandle", "exit_event_candle"),
    "preEntry": ("preEntry", "pre_entry"),
    "during": ("during",),
    "postExit": ("postExit", "post_exit"),
}


def _open_time(candle: Any) -> int | float | str | None:
    """Read a timestamp without retaining any candle price or indicator data."""
    if not isinstance(candle, dict):
        return None
    for key in ("open_time", "openTime"):
        value = candle.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return value
        if isinstance(value, str) and value.strip():
            return value
    return None


def _window_boundary(value: Any) -> dict[str, Any]:
    """Summarize one array or singleton using only its count and open timestamps."""
    if value is None:
        return {"count": 0}
    candles = value if isinstance(value, list) else [value]
    timestamps = [
        timestamp
        for candle in candles
        if (timestamp := _open_time(candle)) is not None
    ]
    boundary: dict[str, Any] = {"count": len(candles)}
    if timestamps:
        boundary["firstOpenTime"] = timestamps[0]
        boundary["lastOpenTime"] = timestamps[-1]
    return boundary


def _project_market_tree(market_data: Any) -> None:
    """Remove candle payloads from every symbol/interval block in place."""
    if not isinstance(market_data, dict):
        return
    for intervals in market_data.values():
        if not isinstance(intervals, dict):
            continue
        for block in intervals.values():
            if not isinstance(block, dict):
                continue
            existing_boundaries = block.get("windowBoundaries")
            boundaries = (
                deepcopy(existing_boundaries)
                if isinstance(existing_boundaries, dict)
                else {}
            )
            for field in CANDLE_WINDOW_FIELDS:
                present = False
                values: list[Any] = []
                for alias in CANDLE_FIELD_ALIASES[field]:
                    if alias not in block:
                        continue
                    present = True
                    value = block.pop(alias)
                    if isinstance(value, list):
                        values.extend(value)
                    elif value is not None:
                        values.append(value)
                if present:
                    boundaries[field] = _window_boundary(values)
            if boundaries:
                block["windowBoundaries"] = boundaries


def project_evidence(
    evidence: dict[str, Any], original_evidence_sha256: str
) -> dict[str, Any]:
    """Return a deep-copied, deterministic compact evidence object.

    The caller supplies the SHA-256 of the exact local full-evidence file bytes.
    Existing compaction hashes and unrelated audit metadata are preserved so
    projecting an already compact object repeatedly is idempotent.
    """
    projected = deepcopy(evidence)
    _project_market_tree(projected.get("market_data"))
    _project_market_tree(projected.get("marketData"))

    existing_compaction = projected.get("evidenceCompaction")
    compaction = (
        deepcopy(existing_compaction)
        if isinstance(existing_compaction, dict)
        else {}
    )
    compaction.setdefault("version", EVIDENCE_COMPACTION_VERSION)
    compaction.setdefault("hashAlgorithm", HASH_ALGORITHM)
    if not compaction.get("originalEvidenceSha256"):
        compaction["originalEvidenceSha256"] = original_evidence_sha256
    projected["evidenceCompaction"] = compaction
    return projected
