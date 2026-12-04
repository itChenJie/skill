from __future__ import annotations

import json
from typing import Any

import pytest
from review_errors import ReviewBatchError
from review_scope import resolve_review_scope


def make_review_config() -> dict[str, Any]:
    return {
        "time_range": {"all_history": True},
        "account_id": None,
        "symbol": None,
        "direction": None,
        "opened_start_time": None,
        "opened_end_time": None,
        "closed_start_time": None,
        "closed_end_time": None,
        "limit": None,
    }


def test_scope_json_replaces_filters_and_maps_closed_time_range() -> None:
    config = make_review_config()
    config.update({"account_id": "old-account", "symbol": "OLD"})
    scope = {
        "time_range": {
            "field": "closed",
            "start": "2026-11-30T00:00:00+08:00",
            "end": "2026-12-06T23:59:59+08:00",
        },
        "account_id": "123456789012345678",
        "symbol": "BTCUSDT",
        "direction": "short",
        "limit": 5,
    }

    resolved = resolve_review_scope(config, json.dumps(scope, ensure_ascii=False))

    assert resolved["account_id"] == "123456789012345678"
    assert resolved["symbol"] == "BTCUSDT"
    assert resolved["direction"] == "SHORT"
    assert resolved["closed_start_time"] == "2026-11-30T00:00:00+08:00"
    assert resolved["closed_end_time"] == "2026-12-06T23:59:59+08:00"
    assert resolved["opened_start_time"] is None
    assert resolved["opened_end_time"] is None
    assert resolved["limit"] == 5


def test_all_history_scope_clears_legacy_time_filters() -> None:
    config = make_review_config()
    config.update(
        {
            "opened_start_time": "2026-01-01T00:00:00+08:00",
            "closed_end_time": "2026-02-01T00:00:00+08:00",
        }
    )

    resolved = resolve_review_scope(
        config, json.dumps({"time_range": {"all_history": True}})
    )

    assert resolved["opened_start_time"] is None
    assert resolved["opened_end_time"] is None
    assert resolved["closed_start_time"] is None
    assert resolved["closed_end_time"] is None


@pytest.mark.parametrize(
    "time_range",
    [
        {},
        {"field": "closed", "start": "2026-11-01T00:00:00+08:00"},
        {
            "field": "closed",
            "start": "2026-12-01T00:00:00+08:00",
            "end": "2026-11-01T00:00:00+08:00",
        },
        {
            "field": "closed",
            "start": "2026-11-01T00:00:00",
            "end": "2026-11-02T00:00:00",
        },
        {
            "field": [],
            "start": "2026-11-01T00:00:00+08:00",
            "end": "2026-11-02T00:00:00+08:00",
        },
    ],
)
def test_invalid_or_incomplete_time_range_is_rejected(
    time_range: dict[str, Any],
) -> None:
    with pytest.raises(ReviewBatchError):
        resolve_review_scope(
            make_review_config(), json.dumps({"time_range": time_range})
        )


@pytest.mark.parametrize(
    "legacy_filters",
    [
        {"closed_start_time": "2026-11-01T00:00:00+08:00"},
        {"closed_end_time": "2026-11-02T00:00:00+08:00"},
        {
            "closed_start_time": "2026-11-01T00:00:00",
            "closed_end_time": "2026-11-02T00:00:00",
        },
        {
            "closed_start_time": "2026-12-01T00:00:00+08:00",
            "closed_end_time": "2026-11-01T00:00:00+08:00",
        },
        {
            "opened_start_time": "2026-11-01T00:00:00+08:00",
            "opened_end_time": "2026-11-02T00:00:00+08:00",
            "closed_start_time": "2026-11-03T00:00:00+08:00",
        },
    ],
)
def test_invalid_or_incomplete_legacy_time_filters_are_rejected(
    legacy_filters: dict[str, Any],
) -> None:
    config = make_review_config()
    config["time_range"] = None
    config.update(legacy_filters)

    with pytest.raises(ReviewBatchError):
        resolve_review_scope(config)


def test_complete_legacy_time_filters_are_normalized() -> None:
    config = make_review_config()
    config["time_range"] = None
    config.update(
        {
            "closed_start_time": "2026-11-01T00:00:00+08:00",
            "closed_end_time": "2026-11-02T00:00:00+08:00",
        }
    )

    resolved = resolve_review_scope(config)

    assert resolved["closed_start_time"] == "2026-11-01T00:00:00+08:00"
    assert resolved["closed_end_time"] == "2026-11-02T00:00:00+08:00"
