#!/usr/bin/env python3
"""Merge normalized trade facts with server-provided market evidence bundles."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd
from trade_review_utils import json_safe, read_normalized_trades, safe_filename

SCHEMA_VERSION = "2.0"


def text_value(value: object) -> str:
    """Convert CSV scalar values to text without preserving NaN."""
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def load_manifest(cache_dir: Path) -> dict[str, dict[str, Any]]:
    """Load the optional manifest, accepting both list and envelope shapes."""
    path = cache_dir / "manifest.json"
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        payload = payload.get("trades", payload.get("entries", []))
    if not isinstance(payload, list):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for entry in payload:
        if isinstance(entry, dict) and entry.get("tradeId"):
            result[str(entry["tradeId"])] = entry
    return result


def append_quality(quality: list[Any], item: Any) -> None:
    """Append a warning once while preserving structured server warnings."""
    marker = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
    existing = {
        json.dumps(existing_item, ensure_ascii=False, sort_keys=True, default=str)
        for existing_item in quality
    }
    if marker not in existing:
        quality.append(item)


def resolve_cache_file(cache_dir: Path, trade_id: str, manifest_entry: dict[str, Any]) -> Path:
    """Prefer the manifest path, falling back to the deterministic trade file."""
    configured = manifest_entry.get("file")
    if configured:
        candidate = Path(str(configured))
        if candidate.is_file():
            return candidate
        if not candidate.is_absolute():
            relative_to_cache = cache_dir / candidate
            if relative_to_cache.is_file():
                return relative_to_cache
            by_name = cache_dir / "market" / candidate.name
            if by_name.is_file():
                return by_name
    return cache_dir / "market" / f"{safe_filename(trade_id)}.json"


def build_evidence(
    trade: dict[str, Any],
    cache_dir: Path,
    manifest_entry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one evidence JSON object without recalculating indicators or windows."""
    entry = manifest_entry or {}
    trade_id = text_value(trade.get("trade_id", ""))
    platform = text_value(trade.get("platform", "")).upper()
    quality: list[Any] = []

    validation_error = text_value(trade.get("validation_error", ""))
    validation_warning = text_value(trade.get("validation_warning", ""))
    if validation_warning:
        append_quality(quality, validation_warning)
    if validation_error:
        append_quality(quality, f"交易记录校验失败: {validation_error}")
        append_quality(quality, "无效记录未请求行情，不应据此评价交易决策")
        return {
            "schema_version": SCHEMA_VERSION,
            "trade": json_safe(trade),
            "market_data": {},
            "data_quality": quality,
        }

    manifest_error = text_value(entry.get("error", ""))
    if manifest_error:
        append_quality(quality, f"行情获取失败: {manifest_error}")
    for warning in entry.get("dataQuality", []) or []:
        append_quality(quality, warning)

    cache_file = resolve_cache_file(cache_dir, trade_id, entry)
    cached: dict[str, Any] = {}
    fetch_failed = bool(manifest_error) or entry.get("status") in {"error", "validation_failed"}
    if fetch_failed:
        if cache_file.is_file():
            append_quality(quality, "本次行情获取失败，未将旧缓存作为本次交易的行情证据")
        else:
            append_quality(quality, f"缺少行情证据缓存: {cache_file}")
    elif cache_file.is_file():
        try:
            payload = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                cached_trade_id = text_value(
                    payload.get("tradeId") or payload.get("trade_id", "")
                )
                if cached_trade_id != trade_id:
                    append_quality(
                        quality,
                        f"行情缓存 tradeId 不匹配（期望 {trade_id}，实际 {cached_trade_id or '缺失'}），"
                        "已忽略该文件，避免使用其他交易的行情证据",
                    )
                else:
                    cached = payload
        except (OSError, json.JSONDecodeError) as exc:
            append_quality(quality, f"无法读取行情证据缓存 {cache_file}: {exc}")
    else:
        append_quality(quality, f"缺少行情证据缓存: {cache_file}")

    for warning in cached.get("dataQuality", []) or []:
        append_quality(quality, warning)
    if platform == "OKEX":
        append_quality(
            quality,
            "OKX 暂无 K 线适配器：该笔标记为缺少行情，继续基于交易事实和公开新闻复盘，不使用 Binance 行情替代。",
        )

    market_data = cached.get("marketData", cached.get("market_data", {}))
    if not isinstance(market_data, dict):
        market_data = {}
    return {
        "schema_version": SCHEMA_VERSION,
        "trade": json_safe(trade),
        "market_data": market_data,
        "data_quality": quality,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trades", required=True)
    parser.add_argument(
        "--cache-dir",
        "--analysis-dir",
        dest="cache_dir",
        default="data/cache",
        help="Directory containing market/ and manifest.json",
    )
    parser.add_argument("--output-dir", default="data/output/evidence")
    args = parser.parse_args()

    trades = read_normalized_trades(args.trades)
    cache_dir = Path(args.cache_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(cache_dir)

    for _, row in trades.iterrows():
        trade = row.to_dict()
        trade_id = text_value(trade.get("trade_id", ""))
        evidence = build_evidence(trade, cache_dir, manifest.get(trade_id))
        target = output_dir / f"{safe_filename(trade_id)}.json"
        target.write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(target)


if __name__ == "__main__":
    main()
