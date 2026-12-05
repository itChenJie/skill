from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from fetch_klines import (
    build_options,
    canonical_hash,
    fetch_trade_contexts,
    trade_request,
)
from generate_report import build_evidence, main as generate_report_main
from market_api import MarketApiError
from trade_review_utils import safe_filename, utc_ms


class FakeContextClient:
    def __init__(self, root_config: dict, fail: bool = False) -> None:
        self.root_config = root_config
        self.fail = fail
        self.calls: list[list[dict]] = []

    def get_trade_context(self, trades: list[dict], options: dict) -> list[dict]:
        self.calls.append(trades)
        if self.fail:
            raise MarketApiError("upstream down")
        return [
            {
                "tradeId": trade["tradeId"],
                "marketData": {
                    "BTCUSDT": {
                        "15m": {
                            "queryRange": {
                                "startTime": 1794180000000,
                                "endTime": 1794198000000,
                                "source": "requested",
                            },
                            "during": [],
                            "entryEventCandle": {"open_time": 1794183300000},
                            "exitEventCandle": {"open_time": 1794194100000},
                        }
                    }
                },
                "dataQuality": [],
            }
            for trade in trades
        ]


def trade_frame(count: int = 3) -> pd.DataFrame:
    base = pd.Timestamp("2026-11-01 00:00:00", tz="UTC")
    return pd.DataFrame(
        [
            {
                "trade_id": str(index + 1),
                "symbol": "BTCUSDT",
                "platform": "BINANCE",
                "open_time": base + pd.Timedelta(hours=index),
                "close_time": base + pd.Timedelta(hours=index + 1),
                "validation_error": "",
            }
            for index in range(count)
        ]
    )


def config() -> dict:
    return {
        "intervals": {"primary": "15m", "context": ["1h", "4h"]},
        "benchmark_symbols": ["BTCUSDT"],
        "lookback_15m": 500,
        "post_exit_15m": 40,
        "context_lookback_days": 30,
        "pre_entry_series_bars": 120,
        "during_max_bars": 1000,
    }


def test_batches_are_split_and_event_candles_survive_cache_roundtrip(tmp_path):
    client = FakeContextClient(config())
    trades = trade_frame(3)

    manifest = fetch_trade_contexts(trades, client, tmp_path, batch_size=2)

    assert [len(call) for call in client.calls] == [2, 1]
    assert [entry["status"] for entry in manifest] == ["ok", "ok", "ok"]
    cache_file = tmp_path / "market" / "1.json"
    assert cache_file.is_file()
    assert json.loads((tmp_path / "manifest.json").read_text())[0]["tradeId"] == "1"
    cached_window = json.loads(cache_file.read_text())["marketData"]["BTCUSDT"]["15m"]
    assert cached_window["queryRange"] == {
        "startTime": 1794180000000,
        "endTime": 1794198000000,
        "source": "requested",
    }
    assert cached_window["entryEventCandle"]["open_time"] == 1794183300000
    assert cached_window["exitEventCandle"]["open_time"] == 1794194100000

    evidence = build_evidence(trades.iloc[0].to_dict(), tmp_path, manifest[0])
    evidence_window = evidence["market_data"]["BTCUSDT"]["15m"]
    assert evidence_window["queryRange"]["source"] == "requested"
    assert evidence_window["entryEventCandle"]["open_time"] == 1794183300000
    assert evidence_window["exitEventCandle"]["open_time"] == 1794194100000


def test_batch_error_is_recorded_in_manifest(tmp_path):
    client = FakeContextClient(config(), fail=True)

    manifest = fetch_trade_contexts(trade_frame(2), client, tmp_path, batch_size=2)

    assert all(entry["status"] == "error" for entry in manifest)
    assert all("upstream down" in entry["error"] for entry in manifest)
    assert not (tmp_path / "market" / "1.json").exists()


def test_evidence_merges_market_data_manifest_and_okr_warning(tmp_path):
    market_dir = tmp_path / "market"
    market_dir.mkdir()
    cached = {
        "tradeId": "1001",
        "marketData": {
            "BTCUSDT": {
                "15m": {
                    "entrySnapshot": {"ema20": 100},
                    "entryEventCandle": {"open_time": 1794183300000, "close": 53.67},
                    "exitEventCandle": {"open_time": 1794194100000, "close": 56.54},
                }
            }
        },
        "dataQuality": ["during 已截断"],
    }
    (market_dir / "1001.json").write_text(json.dumps(cached), encoding="utf-8")
    trade = {
        "trade_id": "1001",
        "platform": "OKEX",
        "roi": 5,
        "realized_pnl": float("nan"),
        "validation_error": "",
        "validation_warning": "",
    }

    evidence = build_evidence(trade, tmp_path, {"dataQuality": []})

    assert evidence["schema_version"] == "2.0"
    window = evidence["market_data"]["BTCUSDT"]["15m"]
    assert window["entrySnapshot"]["ema20"] == 100
    assert window["entryEventCandle"]["open_time"] == 1794183300000
    assert window["exitEventCandle"]["open_time"] == 1794194100000
    assert "during 已截断" in evidence["data_quality"]
    assert any("OKX" in str(item) for item in evidence["data_quality"])
    assert evidence["trade"]["realized_pnl"] is None


def test_missing_cache_and_manifest_error_are_preserved(tmp_path):
    trade = {"trade_id": "1002", "platform": "BINANCE", "validation_error": ""}
    evidence = build_evidence(
        trade,
        tmp_path,
        {"error": "HTTP 500", "dataQuality": [{"code": "UPSTREAM"}]},
    )

    assert any("HTTP 500" in str(item) for item in evidence["data_quality"])
    assert {"code": "UPSTREAM"} in evidence["data_quality"]
    assert any("缺少行情证据缓存" in str(item) for item in evidence["data_quality"])


def test_failed_refresh_does_not_reuse_stale_market_data(tmp_path):
    market_dir = tmp_path / "market"
    market_dir.mkdir()
    stale = {
        "tradeId": "1002",
        "marketData": {"BTCUSDT": {"15m": {"during": [{"close": 1}]}}},
        "dataQuality": [],
    }
    (market_dir / "1002.json").write_text(json.dumps(stale), encoding="utf-8")
    trade = {"trade_id": "1002", "platform": "BINANCE", "validation_error": ""}

    evidence = build_evidence(
        trade,
        tmp_path,
        {"status": "error", "error": "HTTP 500", "dataQuality": []},
    )

    assert evidence["market_data"] == {}
    assert any("旧缓存" in str(item) for item in evidence["data_quality"])


def test_safe_filename_discards_path_separators():
    assert "/" not in safe_filename("../../etc/passwd")
    assert ".." not in safe_filename("..")


def test_cached_evidence_for_another_trade_is_rejected(tmp_path):
    market_dir = tmp_path / "market"
    market_dir.mkdir()
    cached = {
        "tradeId": "1004",
        "marketData": {"BTCUSDT": {"15m": {"during": [{"close": 1}]}}},
        "dataQuality": [],
    }
    (market_dir / "1003.json").write_text(json.dumps(cached), encoding="utf-8")
    trade = {"trade_id": "1003", "platform": "BINANCE", "validation_error": ""}

    evidence = build_evidence(trade, tmp_path, {"status": "ok", "dataQuality": []})

    assert evidence["market_data"] == {}
    assert any("tradeId" in str(item) and "不匹配" in str(item) for item in evidence["data_quality"])


def test_safe_filename_avoids_collision_after_sanitization():
    assert safe_filename("a/b") != safe_filename("a_b")


def test_unsafe_id_cannot_craft_a_collision_with_a_safe_id():
    unsafe_name = safe_filename("a/b")

    assert unsafe_name != safe_filename("a_b_3ec69c85a4")
    assert safe_filename("a_b_3ec69c85a4") == "a_b_3ec69c85a4"


NOW_AFTER_POST_EXIT = utc_ms("2026-12-01T00:00:00Z")


def test_second_run_reuses_matching_complete_cache_without_api_calls(tmp_path):
    trades = trade_frame(2)
    first_client = FakeContextClient(config())
    fetch_trade_contexts(
        trades,
        first_client,
        tmp_path,
        batch_size=2,
        now_ms=NOW_AFTER_POST_EXIT,
    )

    second_client = FakeContextClient(config())
    manifest = fetch_trade_contexts(
        trades,
        second_client,
        tmp_path,
        batch_size=2,
        now_ms=NOW_AFTER_POST_EXIT,
    )

    assert second_client.calls == []
    assert all(entry["status"] == "ok" for entry in manifest)
    assert all(entry["reused"] is True for entry in manifest)
    assert all(entry["requestHash"] for entry in manifest)
    assert all(entry["responseSha256"] for entry in manifest)


def test_refresh_bypasses_reusable_cache(tmp_path):
    trades = trade_frame(1)
    fetch_trade_contexts(
        trades,
        FakeContextClient(config()),
        tmp_path,
        batch_size=2,
        now_ms=NOW_AFTER_POST_EXIT,
    )
    client = FakeContextClient(config())

    fetch_trade_contexts(
        trades,
        client,
        tmp_path,
        batch_size=2,
        refresh=True,
        now_ms=NOW_AFTER_POST_EXIT,
    )

    assert len(client.calls) == 1


def test_changed_market_options_invalidates_cache(tmp_path):
    trades = trade_frame(1)
    fetch_trade_contexts(
        trades,
        FakeContextClient(config()),
        tmp_path,
        batch_size=2,
        now_ms=NOW_AFTER_POST_EXIT,
    )
    changed_config = config()
    changed_config["post_exit_15m"] = 80
    client = FakeContextClient(changed_config)

    fetch_trade_contexts(
        trades,
        client,
        tmp_path,
        batch_size=2,
        now_ms=NOW_AFTER_POST_EXIT,
    )

    assert len(client.calls) == 1


def test_cache_without_query_range_schema_is_refetched(tmp_path):
    trades = trade_frame(1)
    fetch_trade_contexts(
        trades,
        FakeContextClient(config()),
        tmp_path,
        batch_size=2,
        now_ms=NOW_AFTER_POST_EXIT,
    )
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    row = trades.iloc[0]
    legacy_request_hash = canonical_hash(
        {
            "cacheSchemaVersion": 2,
            "trade": trade_request(row),
            "options": build_options(config()),
        }
    )
    manifest[0]["requestHash"] = legacy_request_hash
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    client = FakeContextClient(config())

    fetch_trade_contexts(
        trades,
        client,
        tmp_path,
        batch_size=2,
        now_ms=NOW_AFTER_POST_EXIT,
    )

    assert len(client.calls) == 1


def test_tampered_cache_file_is_fetched_again(tmp_path):
    trades = trade_frame(1)
    fetch_trade_contexts(
        trades,
        FakeContextClient(config()),
        tmp_path,
        batch_size=2,
        now_ms=NOW_AFTER_POST_EXIT,
    )
    (tmp_path / "market" / "1.json").write_text("{tampered", encoding="utf-8")
    client = FakeContextClient(config())

    fetch_trade_contexts(
        trades,
        client,
        tmp_path,
        batch_size=2,
        now_ms=NOW_AFTER_POST_EXIT,
    )

    assert len(client.calls) == 1


def test_recent_close_with_incomplete_post_exit_window_is_refetched(tmp_path):
    base = pd.Timestamp("2026-11-01 00:00:00", tz="UTC")
    trades = trade_frame(1)
    fetch_trade_contexts(
        trades,
        FakeContextClient(config()),
        tmp_path,
        batch_size=2,
        now_ms=utc_ms(base + pd.Timedelta(hours=2)),
    )
    client = FakeContextClient(config())

    fetch_trade_contexts(
        trades,
        client,
        tmp_path,
        batch_size=2,
        now_ms=utc_ms(base + pd.Timedelta(hours=3)),
    )

    assert len(client.calls) == 1


class FailSecondBatchClient(FakeContextClient):
    def get_trade_context(self, trades: list[dict], options: dict) -> list[dict]:
        self.calls.append(trades)
        if len(self.calls) == 2:
            raise MarketApiError("second batch down")
        return [
            {
                "tradeId": trade["tradeId"],
                "marketData": {
                    "BTCUSDT": {
                        "15m": {
                            "queryRange": {
                                "startTime": 1794180000000,
                                "endTime": 1794198000000,
                                "source": "requested",
                            },
                            "during": [],
                            "entryEventCandle": {"open_time": 1794183300000},
                            "exitEventCandle": {"open_time": 1794194100000},
                        }
                    }
                },
                "dataQuality": [],
            }
            for trade in trades
        ]


def test_manifest_checkpoint_preserves_first_successful_batch(tmp_path):
    client = FailSecondBatchClient(config())

    manifest = fetch_trade_contexts(
        trade_frame(3),
        client,
        tmp_path,
        batch_size=2,
        now_ms=NOW_AFTER_POST_EXIT,
    )

    assert [entry["status"] for entry in manifest] == ["ok", "ok", "error"]
    persisted = json.loads((tmp_path / "manifest.json").read_text())
    assert [entry["status"] for entry in persisted] == ["ok", "ok", "error"]


def test_pending_manifest_entry_does_not_load_existing_cache(tmp_path):
    market_dir = tmp_path / "market"
    market_dir.mkdir()
    cached = {
        "tradeId": "1002",
        "symbol": "BTCUSDT",
        "marketData": {"BTCUSDT": {"15m": {"during": []}}},
    }
    (market_dir / "1002.json").write_text(json.dumps(cached), encoding="utf-8")
    trade = {"trade_id": "1002", "symbol": "BTCUSDT", "validation_error": ""}

    evidence = build_evidence(trade, tmp_path, {"status": "pending"})

    assert evidence["market_data"] == {}
    assert any("尚未获取完成" in str(item) for item in evidence["data_quality"])


def test_response_hash_mismatch_is_rejected(tmp_path):
    market_dir = tmp_path / "market"
    market_dir.mkdir()
    cached = {
        "tradeId": "1002",
        "symbol": "BTCUSDT",
        "marketData": {"BTCUSDT": {"15m": {"during": []}}},
    }
    (market_dir / "1002.json").write_text(json.dumps(cached), encoding="utf-8")
    trade = {"trade_id": "1002", "symbol": "BTCUSDT", "validation_error": ""}

    evidence = build_evidence(
        trade,
        tmp_path,
        {"status": "ok", "responseSha256": "does-not-match"},
    )

    assert evidence["market_data"] == {}
    assert any("响应校验" in str(item) for item in evidence["data_quality"])


def test_cached_symbol_mismatch_is_rejected(tmp_path):
    market_dir = tmp_path / "market"
    market_dir.mkdir()
    cached = {
        "tradeId": "1002",
        "symbol": "ETHUSDT",
        "marketData": {"ETHUSDT": {"15m": {"during": []}}},
    }
    (market_dir / "1002.json").write_text(json.dumps(cached), encoding="utf-8")
    trade = {"trade_id": "1002", "symbol": "BTCUSDT", "validation_error": ""}

    evidence = build_evidence(trade, tmp_path, {"status": "ok"})

    assert evidence["market_data"] == {}
    assert any("symbol" in str(item) and "不匹配" in str(item) for item in evidence["data_quality"])


def test_generate_report_cli_writes_full_evidence_and_digest(tmp_path):
    trades_path = tmp_path / "trades.csv"
    pd.DataFrame(
        [
            {
                "trade_id": "1002",
                "symbol": "BTCUSDT",
                "platform": "BINANCE",
                "validation_error": "",
                "validation_warning": "",
            }
        ]
    ).to_csv(trades_path, index=False)
    market_dir = tmp_path / "cache" / "market"
    market_dir.mkdir(parents=True)
    cached = {
        "tradeId": "1002",
        "symbol": "BTCUSDT",
        "marketData": {
            "BTCUSDT": {
                "15m": {
                    "entrySnapshot": {"open_time": 1796000000000, "close": 100},
                    "preEntry": [],
                }
            }
        },
        "dataQuality": [],
    }
    (market_dir / "1002.json").write_text(json.dumps(cached), encoding="utf-8")
    (tmp_path / "cache" / "manifest.json").write_text(
        json.dumps([{"tradeId": "1002", "status": "ok", "dataQuality": []}]),
        encoding="utf-8",
    )
    output_dir = tmp_path / "evidence"
    config_path = Path(__file__).resolve().parents[1] / "config.yaml"

    generate_report_main(
        [
            "--trades",
            str(trades_path),
            "--cache-dir",
            str(tmp_path / "cache"),
            "--output-dir",
            str(output_dir),
            "--config",
            str(config_path),
        ]
    )

    evidence_path = output_dir / "1002.json"
    digest_path = output_dir / "digests" / "1002.md"
    assert json.loads(evidence_path.read_text())["market_data"]["BTCUSDT"]
    digest = digest_path.read_text(encoding="utf-8")
    assert "entrySnapshot" in digest
    assert str(evidence_path) in digest
