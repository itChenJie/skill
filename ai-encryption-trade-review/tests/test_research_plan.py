from __future__ import annotations

import json

import pandas as pd
from research_plan import build_research_plan, write_research_plan


def trade(
    trade_id: str,
    symbol: str,
    open_time: str,
    close_time: str,
    validation_error: str = "",
) -> dict:
    return {
        "trade_id": trade_id,
        "symbol": symbol,
        "platform": "BINANCE",
        "open_time": open_time,
        "close_time": close_time,
        "validation_error": validation_error,
    }


def frame(*rows: dict) -> pd.DataFrame:
    return pd.DataFrame(list(rows))


def test_same_day_trades_share_market_task_but_not_asset_tasks(tmp_path):
    trades = frame(
        trade("1", "BTCUSDT", "2026-12-01 12:00:00+00:00", "2026-12-01 13:00:00+00:00"),
        trade("2", "SOXLUSDT", "2026-12-01 12:30:00+00:00", "2026-12-01 13:30:00+00:00"),
    )

    plan = build_research_plan(trades, "UTC", tmp_path)

    market_tasks = [task for task in plan["tasks"] if task["kind"] == "market"]
    asset_tasks = [task for task in plan["tasks"] if task["kind"] == "asset"]
    assert {(task["date"], tuple(task["trade_ids"])) for task in market_tasks} == {
        ("2026-11-30", ("1", "2")),
        ("2026-12-01", ("1", "2")),
    }
    assert {task["symbol"] for task in asset_tasks} == {"BTCUSDT", "SOXLUSDT"}
    assert all(task["asset_type"] == "unknown" for task in asset_tasks)
    assert all("open_time" in task["trades"][0] for task in market_tasks)


def test_cross_day_trade_is_assigned_to_every_research_date(tmp_path):
    trades = frame(
        trade("9", "SKHYNIXUSDT", "2026-12-01 23:00:00+00:00", "2026-12-02 01:00:00+00:00")
    )

    plan = build_research_plan(trades, "UTC", tmp_path)

    dates = {task["date"] for task in plan["tasks"] if task["kind"] == "asset"}
    assert dates == {"2026-11-30", "2026-12-01", "2026-12-02"}
    december_second = next(
        task
        for task in plan["tasks"]
        if task["kind"] == "asset" and task["date"] == "2026-12-02"
    )
    assignment = december_second["trades"][0]
    assert assignment["trade_id"] == "9"
    assert assignment["entry_search_start"] == "2026-11-30T23:00:00+00:00"
    assert assignment["close_time"] == "2026-12-02T01:00:00+00:00"


def test_invalid_rows_are_excluded(tmp_path):
    trades = frame(
        trade("1", "BTCUSDT", "2026-12-01 12:00:00+00:00", "2026-12-01 13:00:00+00:00"),
        trade(
            "bad",
            "BTCUSDT",
            "",
            "",
            validation_error="缺少开仓时间",
        ),
    )

    plan = build_research_plan(trades, "UTC", tmp_path)

    assert plan["valid_trade_count"] == 1
    assert plan["skipped_trade_ids"] == ["bad"]
    assert all("bad" not in task["trade_ids"] for task in plan["tasks"])


def test_completed_task_and_asset_profile_are_marked_for_reuse(tmp_path):
    trades = frame(
        trade("1", "SOXLUSDT", "2026-12-01 12:00:00+00:00", "2026-12-01 13:00:00+00:00")
    )
    plan = build_research_plan(trades, "UTC", tmp_path)
    task = next(item for item in plan["tasks"] if item["date"] == "2026-12-01")
    task_file = tmp_path / task["file"]
    task_file.parent.mkdir(parents=True)
    task_file.write_text(
        "---\nstatus: complete\n---\n\n## 检索结果\n",
        encoding="utf-8",
    )
    profile = tmp_path / "assets" / "SOXLUSDT.md"
    profile.parent.mkdir(parents=True)
    profile.write_text(
        "---\nstatus: complete\nasset_type: etf\nunderlying: Example ETF\n---\n",
        encoding="utf-8",
    )

    refreshed = build_research_plan(trades, "UTC", tmp_path)

    completed = next(item for item in refreshed["tasks"] if item["id"] == task["id"])
    assert completed["status"] == "complete"
    assert refreshed["assets"][0]["status"] == "complete"
    assert refreshed["assets"][0]["asset_type"] == "etf"


def test_write_plan_outputs_json_and_markdown_without_touching_research_notes(tmp_path):
    trades = frame(
        trade("1", "SKHYNIXUSDT", "2026-12-01 12:00:00+00:00", "2026-12-01 13:00:00+00:00")
    )
    plan = build_research_plan(trades, "UTC", tmp_path)
    task = next(item for item in plan["tasks"] if item["date"] == "2026-12-01")
    task_file = tmp_path / task["file"]
    task_file.parent.mkdir(parents=True)
    task_file.write_text("existing notes", encoding="utf-8")

    write_research_plan(plan, tmp_path)

    assert json.loads((tmp_path / "plan.json").read_text())["plan_version"] == 1
    markdown = (tmp_path / "plan.md").read_text(encoding="utf-8")
    assert "unknown" in markdown
    assert "股票/ETF" in markdown
    assert "SKHYNIXUSDT" in markdown
    assert task_file.read_text(encoding="utf-8") == "existing notes"
