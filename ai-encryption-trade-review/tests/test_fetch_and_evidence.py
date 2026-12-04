from __future__ import annotations

import json

import pandas as pd
from fetch_klines import fetch_trade_contexts
from generate_report import build_evidence
from market_api import MarketApiError
from trade_review_utils import safe_filename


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
                "marketData": {"BTCUSDT": {"15m": {"during": []}}},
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


def test_batches_are_split_and_each_trade_gets_a_cache_file(tmp_path):
    client = FakeContextClient(config())

    manifest = fetch_trade_contexts(trade_frame(3), client, tmp_path, batch_size=2)

    assert [len(call) for call in client.calls] == [2, 1]
    assert [entry["status"] for entry in manifest] == ["ok", "ok", "ok"]
    assert (tmp_path / "market" / "1.json").is_file()
    assert json.loads((tmp_path / "manifest.json").read_text())[0]["tradeId"] == "1"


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
        "marketData": {"BTCUSDT": {"15m": {"entrySnapshot": {"ema20": 100}}}},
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
    assert evidence["market_data"]["BTCUSDT"]["15m"]["entrySnapshot"]["ema20"] == 100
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
