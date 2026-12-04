#!/usr/bin/env python3
"""Merge normalized trade facts with server-provided market evidence bundles."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd
from evidence_digest import render_digest
from market_api import load_config
from trade_review_utils import (
    json_safe,
    read_normalized_trades,
    safe_filename,
    sha256_file,
    write_json_atomic,
    write_text_atomic,
)

SCHEMA_VERSION = "2.0"
SKILL_DIR = Path(__file__).resolve().parents[1]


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
    status = text_value(entry.get("status", ""))
    fetch_failed = bool(manifest_error) or status in {
        "error",
        "validation_failed",
        "pending",
    }
    if status == "pending" and not manifest_error:
        append_quality(quality, "本次行情尚未获取完成，未将旧缓存作为当前行情证据")
    if fetch_failed:
        if status != "pending" and cache_file.is_file():
            append_quality(quality, "本次行情获取失败，未将旧缓存作为本次交易的行情证据")
        elif status != "pending":
            append_quality(quality, f"缺少行情证据缓存: {cache_file}")
    elif cache_file.is_file():
        try:
            expected_hash = text_value(entry.get("responseSha256", ""))
            if expected_hash and sha256_file(cache_file) != expected_hash:
                append_quality(
                    quality,
                    f"行情缓存响应校验失败（SHA-256 不匹配），已忽略该文件: {cache_file}",
                )
            else:
                payload = json.loads(cache_file.read_text(encoding="utf-8"))
                if isinstance(payload, dict):
                    cached_trade_id = text_value(
                        payload.get("tradeId") or payload.get("trade_id", "")
                    )
                    cached_symbol = text_value(payload.get("symbol", "")).upper()
                    expected_symbol = text_value(trade.get("symbol", "")).upper()
                    if cached_trade_id != trade_id:
                        append_quality(
                            quality,
                            f"行情缓存 tradeId 不匹配（期望 {trade_id}，实际 {cached_trade_id or '缺失'}），"
                            "已忽略该文件，避免使用其他交易的行情证据",
                        )
                    elif cached_symbol and expected_symbol and cached_symbol != expected_symbol:
                        append_quality(
                            quality,
                            f"行情缓存 symbol 不匹配（期望 {expected_symbol}，实际 {cached_symbol}），"
                            "已忽略该文件，避免使用其他标的的行情证据",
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


def main(argv: list[str] | None = None) -> int:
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
    parser.add_argument("--config", default=str(SKILL_DIR / "config.yaml"))
    args = parser.parse_args(argv)

    trades = read_normalized_trades(args.trades)
    cache_dir = Path(args.cache_dir)
    output_dir = Path(args.output_dir)
    digest_dir = output_dir / "digests"
    output_dir.mkdir(parents=True, exist_ok=True)
    config = load_config(args.config)
    primary_interval = str(config.get("intervals", {}).get("primary", "15m"))
    manifest = load_manifest(cache_dir)

    for _, row in trades.iterrows():
        trade = row.to_dict()
        trade_id = text_value(trade.get("trade_id", ""))
        evidence = build_evidence(trade, cache_dir, manifest.get(trade_id))
        target = output_dir / f"{safe_filename(trade_id)}.json"
        write_json_atomic(target, evidence)
        digest = render_digest(
            evidence,
            primary_interval=primary_interval,
            evidence_path=target,
        )
        write_text_atomic(digest_dir / f"{safe_filename(trade_id)}.md", digest)
        print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
