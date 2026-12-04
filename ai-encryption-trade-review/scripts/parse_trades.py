#!/usr/bin/env python3
"""Normalize Chinese/English trade CSV/XLSX exports into a stable schema."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any

import pandas as pd

ALIASES = {
    "account": ["账户", "账号", "account"],
    "platform": ["平台", "交易所", "platform", "exchange"],
    "symbol": ["币种", "交易对", "symbol", "合约"],
    "side": ["方向", "持仓方向", "side"],
    "open_time": ["开仓时间", "开仓日期", "open_time", "entry_time"],
    "close_time": ["平仓时间", "平仓日期", "close_time", "exit_time"],
    "entry_price": ["开仓均价", "开仓价格", "entry_price", "open_price"],
    "exit_price": ["平仓均价", "平仓价格", "exit_price", "close_price"],
    "max_qty": ["最大持仓量", "最大持仓数量", "max_qty"],
    "closed_qty": ["已平仓数量", "平仓数量", "closed_qty"],
    "realized_pnl": ["已实现盈亏", "实现盈亏", "realized_pnl", "pnl"],
    "roi": ["ROI", "收益率", "roi"],
    "leverage": ["杠杆", "leverage"],
    "trade_id": ["主键ID", "主键id", "交易ID", "订单ID", "position_round_id", "trade_id", "position_id"],
    "fee": ["手续费", "fee", "commission"],
    "stop_loss": ["止损价", "stop_loss"],
    "take_profit": ["止盈价", "take_profit"],
    "entry_reason": ["开仓原因", "开仓理由", "entry_reason"],
    "exit_reason": ["平仓原因", "平仓理由", "exit_reason"],
    "quote_asset": ["计价币种", "结算币种", "quote_asset"],
}

REQUIRED = ["symbol", "side", "open_time", "close_time", "entry_price", "exit_price"]
NUMERIC_COLUMNS = (
    "entry_price",
    "exit_price",
    "max_qty",
    "closed_qty",
    "realized_pnl",
    "roi",
    "leverage",
    "fee",
    "stop_loss",
    "take_profit",
)
MISSING_TEXT = {"", "nan", "none", "null", "nat", "--"}
SIDES = {
    "做多": "LONG",
    "多": "LONG",
    "long": "LONG",
    "buy": "LONG",
    "做空": "SHORT",
    "空": "SHORT",
    "short": "SHORT",
    "sell": "SHORT",
}


def normalize_header(value: object) -> str:
    """Normalize a spreadsheet header for alias matching."""
    return str(value).strip().lower().replace(" ", "").replace("_", "")


def clean_text(value: object) -> str:
    """Return trimmed text and treat spreadsheet null placeholders as missing."""
    if value is None or pd.isna(value):
        return ""
    text = str(value).strip()
    return "" if text.lower() in MISSING_TEXT else text


def parse_time(value: object, timezone: str) -> pd.Timestamp:
    """Parse naive export timestamps in the configured display timezone."""
    if clean_text(value) == "":
        return pd.NaT
    try:
        timestamp = pd.Timestamp(value)
        if timestamp.tzinfo is None:
            timestamp = timestamp.tz_localize(timezone, ambiguous="NaT", nonexistent="NaT")
        return timestamp.tz_convert("UTC")
    except (ValueError, TypeError, OverflowError):
        return pd.NaT


def parse_number(value: object) -> float:
    """Parse exported numbers without changing the ROI's percentage-point scale."""
    text = clean_text(value)
    if not text:
        return float("nan")
    normalized = text.replace(",", "").replace("％", "%").replace("%", "")
    normalized = normalized.lower().replace("x", "")
    try:
        return float(normalized)
    except ValueError:
        return float("nan")


def roi_unit(value: object) -> str:
    """Identify percentage-point ROI; bare ratios remain explicitly unknown."""
    text = clean_text(value)
    if not text:
        return "unknown"
    return "percent" if "%" in text or "％" in text else "unknown"


def normalize_platform(value: object) -> str:
    """Normalize exchange names while preserving the original display value."""
    platform = clean_text(value).upper()
    if platform in {"BINANCE", "币安", "BINANCEUSDM", "BINANCE_USDM"}:
        return "BINANCE"
    if platform in {"OKX", "OKEX", "欧易"}:
        return "OKEX"
    return platform


def stable_trade_id(source_name: str, source_row: int, symbol: str, open_time: object) -> str:
    """Build a deterministic ID for exports without 主键ID."""
    raw = f"{source_name}|{source_row}|{symbol}|{open_time}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def validate_row(row: pd.Series) -> list[str]:
    """Validate one normalized trade without aborting the rest of the file."""
    errors: list[str] = []
    if row["side"] not in ("LONG", "SHORT"):
        errors.append("方向无法识别")
    if pd.isna(row["open_time"]) or pd.isna(row["close_time"]):
        errors.append("开平仓时间缺失或无效")
    elif row["close_time"] <= row["open_time"]:
        errors.append("平仓时间必须晚于开仓时间")
    if pd.isna(row["entry_price"]) or row["entry_price"] <= 0:
        errors.append("开仓价格无效")
    if pd.isna(row["exit_price"]) or row["exit_price"] <= 0:
        errors.append("平仓价格无效")
    if not row["symbol"]:
        errors.append("币种缺失")
    return errors


def normalize_trades(df: pd.DataFrame, source_name: str, timezone: str) -> pd.DataFrame:
    """Return a normalized copy of an exported trade table."""
    result = df.copy()
    original_columns = list(result.columns)
    lookup = {normalize_header(column): column for column in original_columns}
    rename: dict[Any, str] = {}
    for standard, aliases in ALIASES.items():
        for alias in aliases:
            matched = lookup.get(normalize_header(alias))
            if matched is not None and matched not in rename:
                rename[matched] = standard
                break
    result = result.rename(columns=rename)

    missing = [column for column in REQUIRED if column not in result.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}. Found: {original_columns}")

    result["source_file"] = source_name
    result["source_row"] = range(2, len(result) + 2)

    result["platform_display"] = (
        result["platform"].map(clean_text) if "platform" in result.columns else ""
    )
    result["platform"] = (
        result["platform"].map(normalize_platform) if "platform" in result.columns else ""
    )
    result["symbol"] = result["symbol"].map(
        lambda value: clean_text(value).upper().replace("/", "").replace("-", "")
    )
    result["side"] = result["side"].map(
        lambda value: SIDES.get(clean_text(value).lower(), clean_text(value).upper())
    )
    result["open_time"] = result["open_time"].map(lambda value: parse_time(value, timezone))
    result["close_time"] = result["close_time"].map(lambda value: parse_time(value, timezone))

    for column in NUMERIC_COLUMNS:
        if column not in result.columns:
            continue
        if column == "roi":
            result["roi_raw"] = result[column].map(clean_text)
            result["roi_unit"] = result[column].map(roi_unit)
        result[column] = result[column].map(parse_number)
    if "roi_unit" not in result.columns:
        result["roi_unit"] = "unknown"

    if "trade_id" not in result.columns:
        result["trade_id"] = ""

    used_ids: set[str] = set()
    trade_ids: list[str] = []
    id_warnings: list[str] = []
    for _, row in result.iterrows():
        source_row = int(row["source_row"])
        raw_id = clean_text(row["trade_id"])
        warnings: list[str] = []
        candidate = raw_id
        if not candidate:
            candidate = stable_trade_id(
                source_name, source_row, row["symbol"], row["open_time"]
            )
            warnings.append(f"缺少主键ID，已生成稳定ID {candidate}")
        if candidate in used_ids:
            duplicate = candidate
            candidate = f"{candidate}__row{source_row}"
            suffix = 2
            while candidate in used_ids:
                candidate = f"{duplicate}__row{source_row}_{suffix}"
                suffix += 1
            warnings.append(f"交易ID重复，{duplicate} 已重命名为 {candidate}")
        used_ids.add(candidate)
        trade_ids.append(candidate)
        id_warnings.append(";".join(warnings))
    result["trade_id"] = trade_ids

    errors_by_row: list[str] = []
    for _, row in result.iterrows():
        errors_by_row.append(";".join(validate_row(row)))
    result["validation_error"] = errors_by_row
    result["validation_warning"] = id_warnings
    return result


def read_input(src: Path) -> pd.DataFrame:
    """Read CSV (UTF-8 or GB18030) and Excel inputs."""
    suffix = src.suffix.lower()
    if suffix == ".csv":
        # Keep long position IDs and leading zeros as text; numeric fields are
        # explicitly parsed by normalize_trades below.
        try:
            return pd.read_csv(src, encoding="utf-8-sig", dtype=str)
        except UnicodeDecodeError:
            return pd.read_csv(src, encoding="gb18030", dtype=str)
    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(src)
    raise ValueError("Only CSV/XLSX/XLS are supported")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--timezone", default="Asia/Shanghai")
    args = parser.parse_args()

    src = Path(args.input)
    if not src.exists():
        raise SystemExit(f"Input file not found: {src}")
    try:
        df = read_input(src)
        normalized = normalize_trades(df, src.name, args.timezone)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    normalized.to_csv(output, index=False, encoding="utf-8-sig")

    invalid = normalized[normalized["validation_error"] != ""]
    print(f"Rows: {len(normalized)}, valid: {len(normalized) - len(invalid)}, invalid: {len(invalid)}")
    if not invalid.empty:
        print(invalid[["source_row", "symbol", "validation_error"]].to_string(index=False))
    print(f"Normalized file: {output}")


if __name__ == "__main__":
    main()
