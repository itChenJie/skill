from __future__ import annotations

import pandas as pd
from parse_trades import normalize_trades, read_input


def export_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "主键ID": "1001",
        "账户": "Demo",
        "平台": "Binance",
        "币种": "BTCUSDT",
        "方向": "做多",
        "开仓时间": "2026-11-01 10:15:00",
        "平仓时间": "2026-11-01 13:45:00",
        "开仓均价": "100000",
        "平仓均价": "100500",
        "最大持仓量": "0.01",
        "已平仓数量": "0.01",
        "已实现盈亏": "5",
        "ROI": "1%",
        "杠杆": "2x",
    }
    row.update(overrides)
    return row


def test_real_14_column_xlsx_maps_ids_time_platform_roi_and_leverage(tmp_path):
    source = tmp_path / "trades.xlsx"
    pd.DataFrame([export_row()]).to_excel(source, index=False)

    normalized = normalize_trades(read_input(source), source.name, "Asia/Shanghai")
    row = normalized.iloc[0]

    assert row["trade_id"] == "1001"
    assert row["platform"] == "BINANCE"
    assert row["platform_display"] == "Binance"
    assert row["side"] == "LONG"
    assert row["open_time"] == pd.Timestamp("2026-11-01 02:15:00", tz="UTC")
    assert row["close_time"] == pd.Timestamp("2026-11-01 05:45:00", tz="UTC")
    assert row["roi"] == 1.0
    assert row["roi_unit"] == "percent"
    assert row["leverage"] == 2.0
    assert row["source_row"] == 2
    assert row["validation_error"] == ""


def test_bad_time_and_duplicate_or_missing_ids_do_not_abort_file():
    frame = pd.DataFrame(
        [
            export_row(主键ID="dup", 开仓时间="not-a-time"),
            export_row(主键ID="dup"),
            export_row(主键ID=None),
        ]
    )

    normalized = normalize_trades(frame, "rows.csv", "Asia/Shanghai")

    assert "时间" in normalized.loc[0, "validation_error"]
    assert normalized.loc[1, "validation_error"] == ""
    assert normalized.loc[1, "trade_id"] == "dup__row3"
    assert "重复" in normalized.loc[1, "validation_warning"]
    assert normalized.loc[2, "trade_id"] != ""
    assert normalized.loc[2, "trade_id"].lower() != "nan"
    assert "生成稳定ID" in normalized.loc[2, "validation_warning"]
    assert normalized["trade_id"].is_unique


def test_bare_roi_is_explicitly_unknown_and_percent_is_not_rescaled():
    frame = pd.DataFrame([export_row(ROI="0.02")])
    normalized = normalize_trades(frame, "roi.csv", "Asia/Shanghai")

    assert normalized.loc[0, "roi"] == 0.02
    assert normalized.loc[0, "roi_unit"] == "unknown"

    percent = normalize_trades(
        pd.DataFrame([export_row(ROI="5%")]), "roi.csv", "Asia/Shanghai"
    )
    assert percent.loc[0, "roi"] == 5.0
    assert percent.loc[0, "roi_unit"] == "percent"
