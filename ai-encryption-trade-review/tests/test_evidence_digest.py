from __future__ import annotations

from pathlib import Path

from evidence_digest import render_digest, render_window


def candle(index: int, price: float = 100.0, **overrides: object) -> dict:
    value = {
        "open_time": 1796000000000 + index * 900_000,
        "open": price,
        "high": price + 1,
        "low": price - 1,
        "close": price + 0.5,
        "volume": 1000 + index,
        "ema20": price - 0.2,
        "ema120": price - 1.1,
        "ema20_slope_pct_4": 0.12,
        "ema120_slope_pct_8": 0.34,
        "ema_gap_pct": 0.9,
        "close_to_ema20_pct": 0.7,
        "bullish_engulfing": index % 17 == 0,
        "bearish_engulfing": False,
        "inside_bar": False,
        "long_lower_wick": False,
        "long_upper_wick": False,
        "closed": True,
    }
    value.update(overrides)
    return value


def evidence_with(pre_count: int = 120, during_count: int = 0) -> dict:
    return {
        "schema_version": "2.0",
        "trade": {
            "trade_id": "1001",
            "symbol": "BTCUSDT",
            "platform": "BINANCE",
            "side": "LONG",
            "open_time": "2026-12-01 10:00:00+00:00",
            "close_time": "2026-12-01 11:00:00+00:00",
            "entry_price": 100,
            "exit_price": 101,
            "realized_pnl": 1.5,
            "roi": 2.5,
            "leverage": 3,
        },
        "data_quality": ["缺少部分高周期预热", {"code": "TRUNCATED"}],
        "market_data": {
            "BTCUSDT": {
                "15m": {
                    "cacheStatus": "HIT",
                    "entrySnapshot": candle(pre_count - 1, 100),
                    "exitSnapshot": candle(pre_count + 3, 101),
                    "preEntry": [candle(index) for index in range(pre_count)],
                    "during": [candle(index) for index in range(during_count)],
                    "postExit": [candle(pre_count + 10 + index) for index in range(40)],
                    "totalDuringBars": during_count,
                    "duringTruncated": False,
                    "warnings": [],
                }
            }
        },
    }


def test_digest_preserves_trade_quality_snapshots_and_omission_count():
    evidence = evidence_with(pre_count=120)

    markdown = render_digest(
        evidence,
        primary_interval="15m",
        evidence_path=Path("/tmp/evidence/1001.json"),
    )

    assert "trade_id=1001" in markdown
    assert "缺少部分高周期预热" in markdown
    assert "TRUNCATED" in markdown
    assert "entrySnapshot" in markdown
    assert "exitSnapshot" in markdown
    assert "preEntry total=120 showing=last 12 omitted=108" in markdown
    assert "full_evidence=/tmp/evidence/1001.json" in markdown
    assert "--window preEntry --all" in markdown
    assert markdown.count(" O") <= 12 + 40 + 4 + 2


def test_long_during_window_includes_extremes_and_marks_omissions():
    evidence = evidence_with(pre_count=20, during_count=30)
    during = evidence["market_data"]["BTCUSDT"]["15m"]["during"]
    during[12]["low"] = 50
    during[20]["high"] = 180

    markdown = render_digest(evidence, primary_interval="15m")

    assert "during total=30" in markdown
    assert "omitted=" in markdown
    assert "minLow=50" in markdown
    assert "maxHigh=180" in markdown


def test_event_candles_stay_in_full_evidence_and_out_of_ai_digest():
    evidence = evidence_with(pre_count=20)
    window = evidence["market_data"]["BTCUSDT"]["15m"]
    window["entryEventCandle"] = candle(100, 777.77)
    window["exitEventCandle"] = candle(101, 888.88)

    markdown = render_digest(evidence, primary_interval="15m")

    assert "entryEventCandle" not in markdown
    assert "exitEventCandle" not in markdown
    assert "777.77" not in markdown
    assert "888.88" not in markdown


def test_render_window_can_output_all_rows_and_filter_by_interval():
    evidence = evidence_with(pre_count=20)

    all_rows = render_window(
        evidence,
        interval="15m",
        window="preEntry",
        all_rows=True,
    )
    last_five = render_window(
        evidence,
        interval="15m",
        window="preEntry",
        last=5,
    )

    assert all_rows.count(" O") == 20
    assert last_five.count(" O") == 5
    assert "interval=15m window=preEntry" in all_rows


def test_missing_window_is_reported_instead_of_inventing_candles():
    evidence = evidence_with()

    output = render_window(evidence, interval="4h", window="during")

    assert "未找到" in output
