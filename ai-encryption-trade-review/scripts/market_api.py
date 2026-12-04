#!/usr/bin/env python3
"""Client and response mapping for the trading-monitor market API."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any

import requests
import yaml

SKILL_DIR = Path(__file__).resolve().parents[1]
ENV_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::([^}]*))?\}")


def load_local_env(path: Path) -> None:
    """Load simple KEY=VALUE pairs from a local env file without overriding the process."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, raw_value = line.split("=", 1)
        name = name.removeprefix("export ").strip()
        if not ENV_NAME_PATTERN.fullmatch(name) or name in os.environ:
            continue
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ[name] = value


# Skill 根目录的 .env 是可选的本地配置；真实进程环境变量始终优先。
load_local_env(SKILL_DIR / ".env")


class MarketApiError(RuntimeError):
    """A market API request or response failed."""


class MarketApiAuthError(MarketApiError):
    """The market API rejected the configured token."""


def expand_env(value: Any) -> Any:
    """Expand ${NAME} and ${NAME:default} inside config strings recursively."""
    if isinstance(value, dict):
        return {key: expand_env(item) for key, item in value.items()}
    if isinstance(value, list):
        return [expand_env(item) for item in value]
    if not isinstance(value, str):
        return value

    def replace(match: re.Match[str]) -> str:
        name, default = match.group(1), match.group(2)
        return os.environ.get(name, default if default is not None else "")

    return ENV_PATTERN.sub(replace, value)


def load_config(path: str | Path) -> dict[str, Any]:
    """Load YAML and expand environment variable placeholders."""
    config_path = Path(path)
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise MarketApiError(f"Config root must be a mapping: {config_path}")
    return expand_env(raw)


def get_path(payload: Any, dotted_path: str) -> Any:
    """Read a small dotted response path such as data.trades."""
    current = payload
    for part in dotted_path.split("."):
        if not isinstance(current, dict) or part not in current:
            raise MarketApiError(f"Response path not found: {dotted_path}")
        current = current[part]
    return current


def normalize_kline_tree(value: Any, fields: dict[str, str]) -> Any:
    """Map camelCase kline keys to the Skill's stable snake_case schema."""
    open_source = fields.get("open_time")
    close_source = fields.get("close_time")
    if isinstance(value, dict):
        if open_source and close_source and open_source in value and close_source in value:
            return {
                standard: value[source]
                for standard, source in fields.items()
                if source in value
            }
        return {key: normalize_kline_tree(item, fields) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize_kline_tree(item, fields) for item in value]
    return value


class MarketApiClient:
    """Small requests wrapper for market reads and review-batch writes."""

    def __init__(self, config: dict[str, Any], session: requests.Session | None = None) -> None:
        self.root_config = config
        self.config = config.get("market_api", {})
        if not isinstance(self.config, dict):
            raise MarketApiError("market_api config must be a mapping")
        default_base_url = os.environ.get(
            "TRADING_MONITOR_BASE_URL", "http://127.0.0.1:8089"
        )
        self.base_url = str(self.config.get("base_url") or default_base_url).rstrip("/")
        self.timeout = float(self.config.get("timeout_seconds", 60))
        self.max_retries = int(self.config.get("max_retries", 2))
        self.backoff = float(self.config.get("retry_backoff_seconds", 0.5))
        self.session = session or requests.Session()

        auth = self.config.get("auth", {})
        self.token_env = str(auth.get("token_env", "TRADING_MONITOR_API_TOKEN"))
        self.token_header = str(auth.get("header", "X-API-Token"))
        self.token = os.environ.get(self.token_env, "")

        response = self.config.get("response", {})
        self.code_path = str(response.get("envelope_code_path", "code"))
        self.message_path = str(response.get("envelope_message_path", "message"))
        self.klines_path = str(response.get("klines_path", "data.klines"))
        self.context_trades_path = str(response.get("context_trades_path", "data.trades"))
        self.fields = dict(response.get("fields", {}))

    def _url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return f"{self.base_url}/{path.lstrip('/')}"

    def redact(self, text: object) -> str:
        """Remove the configured token before an error is printed or persisted."""
        rendered = str(text)
        if self.token:
            rendered = rendered.replace(self.token, "[REDACTED]")
        return rendered

    def _check_envelope(self, body: Any, url: str = "") -> None:
        try:
            code = get_path(body, self.code_path)
        except MarketApiError as exc:
            raise MarketApiError(self.redact(exc)) from exc
        if str(code) != "0":
            message = "未知业务错误"
            try:
                message = str(get_path(body, self.message_path))
            except MarketApiError:
                pass
            raise MarketApiError(
                self.redact(
                    f"market API code={code}: {message}; url={url}"
                )
            )

    def request_json(
        self, method: str, path: str, *, params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Perform an HTTP JSON request with bounded retries for transient failures."""
        headers = {}
        if self.token:
            headers[self.token_header] = self.token
        url = self._url(path)
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers=headers,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(self.backoff * (2**attempt))
                    continue
                raise MarketApiError(
                    self.redact(f"无法连接 trading-monitor: url={url}, error={exc}")
                ) from exc

            if response.status_code in (401, 403):
                raise MarketApiAuthError(
                    self.redact(
                        f"trading-monitor 返回 HTTP {response.status_code}, url={url}；"
                        f"请确认环境变量 {self.token_env} 与服务端 "
                        "TRADING_MONITOR_API_TOKEN 一致，并确认 Token 具有行情读取和复盘写入权限"
                    )
                )
            if response.status_code == 429 or response.status_code >= 500:
                last_error = MarketApiError(
                    self.redact(
                        f"HTTP {response.status_code}, url={url}: {response.text[:300]}"
                    )
                )
                if attempt < self.max_retries:
                    time.sleep(self.backoff * (2**attempt))
                    continue
                raise MarketApiError(str(last_error)) from last_error
            if response.status_code >= 400:
                raise MarketApiError(
                    self.redact(
                        f"HTTP {response.status_code}, url={url}: {response.text[:300]}"
                    )
                )
            try:
                body = response.json()
            except ValueError as exc:
                raise MarketApiError(
                    f"market API 返回了非 JSON 响应: "
                    f"HTTP {response.status_code}, url={url}"
                ) from exc
            if not isinstance(body, dict):
                raise MarketApiError(
                    f"market API 响应根节点必须是对象: "
                    f"HTTP {response.status_code}, url={url}"
                )
            self._check_envelope(body, url)
            return body

        raise MarketApiError(str(last_error or "trading-monitor API request failed"))

    def get_klines(
        self,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
        *,
        platform: str | None = None,
        include_indicators: bool = True,
    ) -> dict[str, Any]:
        """Fetch one raw/indicator K-line range through GET /market/klines."""
        request_config = self.config.get("request", {})
        if str(request_config.get("time_unit", "ms")) != "ms":
            raise MarketApiError("当前 Skill 仅支持 request.time_unit=ms")
        params = {
            str(request_config.get("symbol_param", "symbol")): symbol,
            str(request_config.get("interval_param", "interval")): interval,
            str(request_config.get("start_param", "startTime")): start_ms,
            str(request_config.get("end_param", "endTime")): end_ms,
            "includeIndicators": str(include_indicators).lower(),
        }
        platform_param = str(request_config.get("platform_param", "platform"))
        if platform:
            params[platform_param] = platform

        path = str(self.config.get("klines_path", "/market/klines"))
        body = self.request_json("GET", path, params=params)
        klines = get_path(body, self.klines_path)
        if not isinstance(klines, list):
            raise MarketApiError(f"{self.klines_path} 必须是数组")
        normalized = normalize_kline_tree(klines, self.fields)

        parts = self.klines_path.split(".")
        payload: dict[str, Any] = {}
        if len(parts) > 1:
            parent = get_path(body, ".".join(parts[:-1]))
            if isinstance(parent, dict):
                payload = dict(parent)
        payload["klines"] = normalized
        return payload

    def get_trade_context(
        self, trades: list[dict[str, Any]], options: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Fetch assembled market windows for a batch of trades."""
        path = str(self.config.get("trade_context_path", "/market/trade-context"))
        body = self.request_json(
            "POST", path, json_body={"trades": trades, "options": options}
        )
        rows = get_path(body, self.context_trades_path)
        if not isinstance(rows, list):
            raise MarketApiError(f"{self.context_trades_path} 必须是数组")
        normalized = normalize_kline_tree(rows, self.fields)
        return [row for row in normalized if isinstance(row, dict)]
