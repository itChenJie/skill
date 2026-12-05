from __future__ import annotations

from copy import deepcopy
import json

import pytest

from evidence_projection import CANDLE_WINDOW_FIELDS, project_evidence

ORIGINAL_SHA256 = "a" * 64


def candle(open_time: int, close: float = 100.0) -> dict:
    return {"open_time": open_time, "close": close, "ema20": 99.0}


def full_evidence() -> dict:
    return {
        "schema_version": "2.0",
        "trade": {"trade_id": "1001", "symbol": "BTCUSDT"},
        "data_quality": ["warning"],
        "rootUnknown": {"keep": [1, 2]},
        "market_data": {
            "BTCUSDT": {
                "15m": {
                    "queryRange": {
                        "startTime": 100,
                        "endTime": 400,
                        "source": "requested",
                    },
                    "cacheStatus": "complete",
                    "warnings": ["truncated"],
                    "totalDuringBars": 2,
                    "duringTruncated": True,
                    "customMetadata": {"keep": True},
                    "entrySnapshot": candle(110),
                    "exitSnapshot": candle(390),
                    "entryEventCandle": candle(120),
                    "exitEventCandle": candle(380),
                    "preEntry": [candle(100), candle(110)],
                    "during": [],
                    "postExit": None,
                }
            }
        },
    }


def test_project_evidence_deep_copies_and_preserves_non_candle_fields() -> None:
    evidence = full_evidence()
    original = deepcopy(evidence)

    projected = project_evidence(evidence, ORIGINAL_SHA256)

    assert evidence == original
    assert projected is not evidence
    assert projected["trade"] == evidence["trade"]
    assert projected["data_quality"] == ["warning"]
    assert projected["rootUnknown"] == {"keep": [1, 2]}
    assert projected["evidenceCompaction"] == {
        "version": 1,
        "originalEvidenceSha256": ORIGINAL_SHA256,
        "hashAlgorithm": "sha256-file-bytes",
    }

    window = projected["market_data"]["BTCUSDT"]["15m"]
    for field in CANDLE_WINDOW_FIELDS:
        assert field not in window
    assert window["queryRange"] == {
        "startTime": 100,
        "endTime": 400,
        "source": "requested",
    }
    assert window["cacheStatus"] == "complete"
    assert window["warnings"] == ["truncated"]
    assert window["totalDuringBars"] == 2
    assert window["duringTruncated"] is True
    assert window["customMetadata"] == {"keep": True}
    assert window["windowBoundaries"] == {
        "entrySnapshot": {
            "count": 1,
            "firstOpenTime": 110,
            "lastOpenTime": 110,
        },
        "exitSnapshot": {
            "count": 1,
            "firstOpenTime": 390,
            "lastOpenTime": 390,
        },
        "entryEventCandle": {
            "count": 1,
            "firstOpenTime": 120,
            "lastOpenTime": 120,
        },
        "exitEventCandle": {
            "count": 1,
            "firstOpenTime": 380,
            "lastOpenTime": 380,
        },
        "preEntry": {"count": 2, "firstOpenTime": 100, "lastOpenTime": 110},
        "during": {"count": 0},
        "postExit": {"count": 0},
    }
    assert '"close"' not in json.dumps(projected)
    assert '"ema20"' not in json.dumps(projected)


def test_project_evidence_supports_camel_case_and_missing_timestamps() -> None:
    evidence = {
        "marketData": {
            "XYZUSDT": {
                "7h": {
                    "queryRange": {"startTime": 1, "endTime": 2},
                    "entryEventCandle": {"openTime": 30, "close": 12},
                    "exitEventCandle": None,
                    "preEntry": [None, {"close": 11}, {"openTime": 20}],
                    "during": [],
                    "unknownIntervalField": "kept",
                }
            }
        },
        "market_data": None,
    }

    projected = project_evidence(evidence, ORIGINAL_SHA256)

    window = projected["marketData"]["XYZUSDT"]["7h"]
    assert window["queryRange"] == {"startTime": 1, "endTime": 2}
    assert window["unknownIntervalField"] == "kept"
    assert window["windowBoundaries"] == {
        "entryEventCandle": {
            "count": 1,
            "firstOpenTime": 30,
            "lastOpenTime": 30,
        },
        "exitEventCandle": {"count": 0},
        "preEntry": {"count": 3, "firstOpenTime": 20, "lastOpenTime": 20},
        "during": {"count": 0},
    }
    assert "entrySnapshot" not in window["windowBoundaries"]
    assert "postExit" not in window["windowBoundaries"]


def test_project_evidence_removes_snake_case_candle_payloads() -> None:
    evidence = {
        "market_data": {
            "BTCUSDT": {
                "15m": {
                    "entry_snapshot": candle(100),
                    "exit_snapshot": candle(200),
                    "entry_event_candle": candle(110),
                    "exit_event_candle": candle(190),
                    "pre_entry": [candle(90)],
                    "during": [candle(120), candle(180)],
                    "post_exit": [candle(210)],
                }
            }
        }
    }

    projected = project_evidence(evidence, ORIGINAL_SHA256)
    window = projected["market_data"]["BTCUSDT"]["15m"]

    for alias in (
        "entry_snapshot",
        "exit_snapshot",
        "entry_event_candle",
        "exit_event_candle",
        "pre_entry",
        "during",
        "post_exit",
    ):
        assert alias not in window
    assert window["windowBoundaries"]["preEntry"] == {
        "count": 1,
        "firstOpenTime": 90,
        "lastOpenTime": 90,
    }
    assert window["windowBoundaries"]["during"]["count"] == 2
    assert '"close"' not in json.dumps(projected)
    assert '"ema20"' not in json.dumps(projected)


@pytest.mark.parametrize(
    "evidence",
    [
        {},
        {"market_data": None, "marketData": None},
        {"market_data": []},
        {"market_data": {"BTCUSDT": None}},
        {"market_data": {"BTCUSDT": {"15m": None}}},
    ],
)
def test_project_evidence_handles_null_and_missing_market_trees(
    evidence: dict,
) -> None:
    projected = project_evidence(evidence, ORIGINAL_SHA256)

    assert projected["evidenceCompaction"]["originalEvidenceSha256"] == ORIGINAL_SHA256
    assert projected.get("market_data") == evidence.get("market_data")
    assert projected.get("marketData") == evidence.get("marketData")


def test_project_evidence_is_idempotent_and_preserves_existing_audit_fields() -> None:
    evidence = full_evidence()
    window = evidence["market_data"]["BTCUSDT"]["15m"]
    window["windowBoundaries"] = {
        "legacyUnknown": {"count": 4},
        "preEntry": {"count": 99, "firstOpenTime": 1, "lastOpenTime": 99},
    }
    evidence["evidenceCompaction"] = {
        "version": 1,
        "originalEvidenceSha256": "b" * 64,
        "hashAlgorithm": "sha256-stored-evidence-json",
        "migratedAt": "2026-12-04T00:00:00Z",
    }

    projected = project_evidence(evidence, ORIGINAL_SHA256)
    repeated = project_evidence(projected, "c" * 64)

    assert repeated == projected
    assert projected["evidenceCompaction"]["originalEvidenceSha256"] == "b" * 64
    assert projected["evidenceCompaction"]["hashAlgorithm"] == (
        "sha256-stored-evidence-json"
    )
    assert projected["evidenceCompaction"]["migratedAt"] == (
        "2026-12-04T00:00:00Z"
    )
    assert projected["market_data"]["BTCUSDT"]["15m"]["windowBoundaries"][
        "legacyUnknown"
    ] == {"count": 4}
