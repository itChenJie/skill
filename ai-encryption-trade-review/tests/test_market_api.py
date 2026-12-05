from __future__ import annotations

import os
from pathlib import Path

import pytest
from market_api import MarketApiAuthError, MarketApiClient, load_config, load_local_env

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.yaml"


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self) -> dict:
        return self._payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []

    def request(self, method: str, url: str, **kwargs) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.responses.pop(0)


def make_client(session: FakeSession, monkeypatch: pytest.MonkeyPatch) -> MarketApiClient:
    monkeypatch.setenv("TRADING_MONITOR_API_TOKEN", "secret-token")
    config = load_config(CONFIG_PATH)
    return MarketApiClient(config, session=session)


def test_get_klines_sends_token_and_maps_response_fields(monkeypatch):
    response = FakeResponse(
        200,
        {
            "code": 0,
            "message": "ok",
            "data": {
                "cacheStatus": "HIT",
                "klines": [
                    {
                        "openTime": 1,
                        "closeTime": 2,
                        "open": "100",
                        "ema20": 101.5,
                        "bullishEngulfing": True,
                    }
                ],
            },
        },
    )
    session = FakeSession([response])
    client = make_client(session, monkeypatch)

    payload = client.get_klines("BTCUSDT", "15m", 1, 2, platform="BINANCE")

    assert payload["cacheStatus"] == "HIT"
    assert payload["klines"][0]["open_time"] == 1
    assert payload["klines"][0]["close_time"] == 2
    assert payload["klines"][0]["ema20"] == 101.5
    assert payload["klines"][0]["bullish_engulfing"] is True
    call = session.calls[0]
    assert call["headers"]["X-API-Token"] == "secret-token"
    assert call["params"]["platform"] == "BINANCE"
    assert call["params"]["startTime"] == 1
    assert call["params"]["endTime"] == 2


def test_401_raises_actionable_auth_error(monkeypatch):
    session = FakeSession([FakeResponse(401, {"code": 10001}, "unauthorized")])
    client = make_client(session, monkeypatch)

    with pytest.raises(MarketApiAuthError, match="TRADING_MONITOR_API_TOKEN"):
        client.get_klines("BTCUSDT", "15m", 1, 2)


def test_transient_500_is_retried(monkeypatch):
    monkeypatch.setattr("market_api.time.sleep", lambda _seconds: None)
    session = FakeSession(
        [
            FakeResponse(500, text="upstream"),
            FakeResponse(200, {"code": 0, "data": {"trades": []}}),
        ]
    )
    client = make_client(session, monkeypatch)

    rows = client.get_trade_context([], {})

    assert rows == []
    assert len(session.calls) == 2
    assert session.calls[1]["method"] == "POST"
    assert session.calls[1]["json"] == {"trades": [], "options": {}}


def test_context_response_maps_nested_snapshots_and_event_candles(monkeypatch):
    session = FakeSession(
        [
            FakeResponse(
                200,
                {
                    "code": 0,
                    "data": {
                        "trades": [
                            {
                                "tradeId": "1001",
                                "marketData": {
                                    "BTCUSDT": {
                                        "15m": {
                                            "entrySnapshot": {
                                                "openTime": 1,
                                                "closeTime": 2,
                                                "ema120": 99.0,
                                            },
                                            "entryEventCandle": {
                                                "openTime": 3,
                                                "closeTime": 4,
                                                "close": "101.2",
                                            },
                                            "exitEventCandle": {
                                                "openTime": 5,
                                                "closeTime": 6,
                                                "close": "103.4",
                                            },
                                        }
                                    }
                                },
                            }
                        ]
                    },
                },
            )
        ]
    )
    client = make_client(session, monkeypatch)

    rows = client.get_trade_context([], {})
    window = rows[0]["marketData"]["BTCUSDT"]["15m"]
    assert window["entrySnapshot"]["open_time"] == 1
    assert window["entrySnapshot"]["ema120"] == 99.0
    assert window["entryEventCandle"]["open_time"] == 3
    assert window["entryEventCandle"]["close"] == "101.2"
    assert window["exitEventCandle"]["open_time"] == 5
    assert window["exitEventCandle"]["close_time"] == 6


def test_load_local_env_reads_quoted_value_and_preserves_process_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("REVIEW_TEST_TOKEN='a&*value'\n", encoding="utf-8")
    monkeypatch.delenv("REVIEW_TEST_TOKEN", raising=False)

    load_local_env(env_file)
    assert os.environ["REVIEW_TEST_TOKEN"] == "a&*value"

    monkeypatch.setenv("REVIEW_TEST_TOKEN", "from-process")
    load_local_env(env_file)
    assert os.environ["REVIEW_TEST_TOKEN"] == "from-process"
