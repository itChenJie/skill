from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
import review_batch
from market_api import MarketApiAuthError, MarketApiError
from parse_trades import normalize_trades, read_input
from evidence_projection import CANDLE_WINDOW_FIELDS
from review_batch import (
    DEFAULT_EXPORT_HEADERS,
    ReviewBatchClient,
    ReviewBatchError,
    build_create_request,
    prepare_batch,
    publish_one,
    truncate_error_message,
)
from trade_review_utils import sha256_file

TOKEN = "unit-test-secret-token"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.yaml"


class FakeResponse:
    def __init__(
        self, status_code: int, payload: dict[str, Any] | None = None, text: str = ""
    ) -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else envelope()
        self.text = text

    def json(self) -> dict[str, Any]:
        return self._payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self.responses:
            raise AssertionError(f"Unexpected HTTP request: {method} {url}")
        return self.responses.pop(0)


def envelope(data: Any = None, code: int = 0, message: str = "ok") -> dict[str, Any]:
    return {"code": code, "message": message, "data": data}


def batch_data(
    batch_id: str = "b1", run_key: str = "run-key-1", total: int = 1
) -> dict[str, Any]:
    return {
        "id": batch_id,
        "runKey": run_key,
        "status": "OPEN",
        "totalCount": total,
        "completedCount": 0,
        "failedCount": 0,
        "pendingCount": total,
        "summaryMarkdown": None,
        "createdTime": "2026-12-01T00:00:00Z",
        "updatedTime": "2026-12-01T00:00:00Z",
    }


def review_record(
    trade_id: str,
    review_id: str,
    *,
    roi: str = "5.00%",
    opened_at: str = "2026-11-01 10:15:00",
) -> dict[str, Any]:
    values = [
        trade_id,
        "Demo Account",
        "Binance",
        "BTCUSDT",
        "做多",
        opened_at,
        "2026-11-01 13:45:00",
        "100000.12345678",
        "100500.87654321",
        "0.01000000",
        "0.01000000",
        "5.00000000",
        roi,
        "2x",
    ]
    return {
        "reviewId": review_id,
        "batchId": "b1",
        "status": "PENDING",
        "errorMessage": None,
        "history": {
            "id": trade_id,
            "idText": trade_id,
            "accountName": "Demo Account",
            "platform": "BINANCE",
            "symbol": "BTCUSDT",
            "direction": "LONG",
            "openedAt": opened_at,
            "closedAt": "2026-11-01 13:45:00",
        },
        "exportHeaders": list(DEFAULT_EXPORT_HEADERS),
        "exportValues": values,
        "factsHash": "facts-hash",
        "roundIdSnapshot": trade_id,
        "aiUpdatedTime": None,
    }


def page_data(
    records: list[dict[str, Any]], total: int, page: int, size: int
) -> dict[str, Any]:
    return {"total": total, "page": page, "size": size, "records": records}


def make_config(page_size: int = 50) -> dict[str, Any]:
    return {
        "timezone": "Asia/Shanghai",
        "review": {
            "time_range": {"all_history": True},
            "account_id": None,
            "symbol": None,
            "direction": None,
            "opened_start_time": None,
            "opened_end_time": None,
            "closed_start_time": None,
            "closed_end_time": None,
            "limit": None,
            "page_size": page_size,
        },
        "market_api": {
            "base_url": "http://monitor.test",
            "timeout_seconds": 1,
            "max_retries": 0,
            "retry_backoff_seconds": 0,
            "auth": {
                "header": "X-API-Token",
                "token_env": "TRADING_MONITOR_API_TOKEN",
            },
            "response": {
                "envelope_code_path": "code",
                "envelope_message_path": "message",
            },
        },
    }


@pytest.fixture(autouse=True)
def token_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADING_MONITOR_API_TOKEN", TOKEN)
    monkeypatch.setenv("TRADING_MONITOR_BASE_URL", "http://monitor.test")


def make_client(session: FakeSession) -> ReviewBatchClient:
    return ReviewBatchClient(make_config(), session=session)


def prepare_responses(
    records_by_page: list[list[dict[str, Any]]], total: int, run_key: str = "run-key-1"
) -> list[FakeResponse]:
    responses = [FakeResponse(200, envelope(batch_data(total=total, run_key=run_key)))]
    for index, records in enumerate(records_by_page, start=1):
        responses.append(
            FakeResponse(200, envelope(page_data(records, total, index, len(records))))
        )
    return responses


def make_local_batch(
    tmp_path: Path,
    items: list[dict[str, str]],
    *,
    batch_id: str = "b1",
) -> Path:
    batch_dir = tmp_path / "batches" / batch_id
    (batch_dir / "reports").mkdir(parents=True)
    (batch_dir / "evidence").mkdir()
    state = {
        "runKey": "run-key-1",
        "batch": batch_data(batch_id=batch_id),
        "pagination": {"total": len(items), "complete": True},
        "items": items,
    }
    (batch_dir / "batch.json").write_text(json.dumps(state), encoding="utf-8")
    return batch_dir


def write_review_files(
    batch_dir: Path, trade_id: str, *, evidence_trade_id: str | None = None
) -> None:
    (batch_dir / "reports" / f"{trade_id}.md").write_text(
        f"# Review {trade_id}\n\n决策质量分析。\n", encoding="utf-8"
    )
    evidence = {
        "schema_version": "2.0",
        "trade": {"trade_id": evidence_trade_id or trade_id, "symbol": "BTCUSDT"},
        "market_data": {
            "BTCUSDT": {
                "15m": {
                    "queryRange": {
                        "startTime": 1794180000000,
                        "endTime": 1794198000000,
                        "source": "requested",
                    },
                    "warnings": ["keep-warning"],
                    "cacheStatus": "complete",
                    "totalDuringBars": 1,
                    "duringTruncated": False,
                    "entrySnapshot": {"open_time": 1794183000000, "close": 1},
                    "exitSnapshot": {"open_time": 1794194400000, "close": 2},
                    "entryEventCandle": {"open_time": 1794183300000, "close": 3},
                    "exitEventCandle": {"open_time": 1794194100000, "close": 4},
                    "preEntry": [{"open_time": 1794180000000, "close": 5}],
                    "during": [{"open_time": 1794183600000, "close": 6}],
                    "postExit": [{"open_time": 1794195000000, "close": 7}],
                }
            }
        },
        "data_quality": [],
        "unknown_root_field": {"keep": True},
    }
    (batch_dir / "evidence" / f"{trade_id}.json").write_text(
        json.dumps(evidence), encoding="utf-8"
    )


def run_cli(
    monkeypatch: pytest.MonkeyPatch, client: ReviewBatchClient, argv: list[str]
) -> int:
    monkeypatch.setattr(review_batch, "ReviewBatchClient", lambda config: client)
    return review_batch.main([*argv, "--config", str(CONFIG_PATH)])


def test_prepare_paginates_and_preserves_14_columns_and_review_mapping(
    tmp_path: Path,
) -> None:
    long_id = "900719925474099312345"
    first = review_record(long_id, "review-1", roi="5.00%")
    second = review_record("1002", "review-2", roi="-1.20％")
    third = review_record("1003", "review-3", opened_at="2026/10/01 08:00:00")
    expected_rows = [
        first["exportValues"],
        second["exportValues"],
        third["exportValues"],
    ]
    session = FakeSession(
        [
            FakeResponse(200, envelope(batch_data(total=3))),
            FakeResponse(200, envelope(page_data([first, second], 3, 1, 2))),
            FakeResponse(200, envelope(page_data([third], 3, 2, 2))),
        ]
    )
    client = make_client(session)
    config = make_config(page_size=2)

    batch_dir, state = prepare_batch(config, tmp_path / "batches", client)

    assert [call["method"] for call in session.calls] == ["POST", "GET", "GET"]
    create_body = session.calls[0]["json"]
    assert create_body == {
        "runKey": state["runKey"],
        "accountId": None,
        "symbol": None,
        "direction": None,
        "openedStartTime": None,
        "openedEndTime": None,
        "closedStartTime": None,
        "closedEndTime": None,
        "limit": None,
    }
    assert session.calls[1]["params"] == {"page": 1, "size": 2}
    assert session.calls[2]["params"] == {"page": 2, "size": 2}
    assert state["pagination"] == {
        "total": 3,
        "pageSize": 2,
        "pages": 2,
        "fetched": 3,
        "complete": True,
    }
    assert [(item["reviewId"], item["trade_id"]) for item in state["items"]] == [
        ("review-1", long_id),
        ("review-2", "1002"),
        ("review-3", "1003"),
    ]

    with (batch_dir / "trades.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == DEFAULT_EXPORT_HEADERS
    assert rows[1:] == expected_rows
    assert all(len(row) == 14 for row in rows)

    raw = (batch_dir / "trades.csv").read_text(encoding="utf-8-sig")
    assert long_id in raw
    assert "9.007199254740993e+20" not in raw.lower()
    assert "5.00%" in raw
    assert "2026/10/01 08:00:00" in raw

    parsed = read_input(batch_dir / "trades.csv")
    assert parsed.loc[0, "主键ID"] == long_id
    normalized = normalize_trades(parsed, "trades.csv", "Asia/Shanghai")
    assert normalized.loc[0, "trade_id"] == long_id
    assert normalized.loc[0, "roi_raw"] == "5.00%"
    assert normalized.loc[0, "roi"] == 5.0


def test_resume_uses_local_batch_json_run_key_without_create_or_get(
    tmp_path: Path,
) -> None:
    record = review_record("1001", "review-1")
    first_session = FakeSession(prepare_responses([[record]], 1))
    first_client = make_client(first_session)
    output_root = tmp_path / "batches"
    batch_dir, first_state = prepare_batch(make_config(), output_root, first_client)

    second_session = FakeSession(
        [FakeResponse(200, envelope(page_data([record], 1, 1, 50)))]
    )
    second_client = make_client(second_session)
    resumed_dir, resumed_state = prepare_batch(
        make_config(), output_root, second_client, resume_batch="b1"
    )

    assert resumed_dir == batch_dir
    assert resumed_state["runKey"] == first_state["runKey"]
    assert [call["method"] for call in second_session.calls] == ["GET"]
    assert second_session.calls[0]["url"].endswith("/b1/reviews")


def test_prepare_cli_prints_directory_total_and_next_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    record = review_record("1001", "review-1")
    session = FakeSession(prepare_responses([[record]], 1))
    client = make_client(session)
    output_root = tmp_path / "batches"

    exit_code = run_cli(
        monkeypatch,
        client,
        [
            "prepare",
            "--output-root",
            str(output_root),
            "--scope-json",
            json.dumps({"time_range": {"all_history": True}}),
        ],
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert str(output_root / "b1") in captured.out
    assert "total: 1" in captured.out
    assert "parse_trades.py" in captured.out
    assert "fetch_klines.py" in captured.out
    assert "generate_report.py" in captured.out
    assert "review_batch.py publish --batch-id b1 --all" in captured.out
    assert TOKEN not in captured.out


def test_pending_run_key_is_reused_after_create_before_pagination_failure(
    tmp_path: Path,
) -> None:
    record = review_record("1001", "review-1")
    output_root = tmp_path / "batches"
    failing_session = FakeSession(
        [
            FakeResponse(200, envelope(batch_data(total=1))),
            FakeResponse(500, text="temporary failure"),
        ]
    )
    with pytest.raises(MarketApiError):
        prepare_batch(make_config(), output_root, make_client(failing_session))

    retry_session = FakeSession(prepare_responses([[record]], 1))
    _, state = prepare_batch(make_config(), output_root, make_client(retry_session))

    first_run_key = failing_session.calls[0]["json"]["runKey"]
    second_run_key = retry_session.calls[0]["json"]["runKey"]
    assert first_run_key == second_run_key == state["runKey"]
    assert not (output_root / "pending-run.json").exists()


def test_create_request_maps_filters_and_string_account_id() -> None:
    config = make_config()
    config["review"].update(
        {
            "account_id": 123456789012345678,
            "symbol": "BTCUSDT",
            "direction": "LONG",
            "opened_start_time": "2026-11-01T00:00:00+08:00",
            "limit": 25,
        }
    )

    request = build_create_request(config["review"], "run-1")

    assert request["accountId"] == "123456789012345678"
    assert request["symbol"] == "BTCUSDT"
    assert request["direction"] == "LONG"
    assert request["openedStartTime"] == "2026-11-01T00:00:00+08:00"
    assert request["limit"] == 25
    assert request["closedStartTime"] is None


def test_new_prepare_requires_explicit_time_range(tmp_path: Path) -> None:
    config = make_config()
    config["review"]["time_range"] = None
    session = FakeSession([])

    with pytest.raises(ReviewBatchError, match="时间范围"):
        prepare_batch(config, tmp_path / "batches", make_client(session))

    assert session.calls == []


def test_pending_run_reuses_stored_scope_when_new_scope_is_omitted(
    tmp_path: Path,
) -> None:
    output_root = tmp_path / "batches"
    output_root.mkdir(parents=True)
    pending_request = {
        "runKey": "run-pending",
        "accountId": None,
        "symbol": None,
        "direction": None,
        "openedStartTime": None,
        "openedEndTime": None,
        "closedStartTime": "2026-11-30T00:00:00+08:00",
        "closedEndTime": "2026-12-06T23:59:59+08:00",
        "limit": None,
    }
    (output_root / "pending-run.json").write_text(
        json.dumps({"runKey": "run-pending", "request": pending_request}),
        encoding="utf-8",
    )
    config = make_config()
    config["review"].update(
        {
            "time_range": None,
            "closed_start_time": "2020-01-01T00:00:00+08:00",
            "closed_end_time": "2020-01-02T00:00:00+08:00",
        }
    )
    session = FakeSession(prepare_responses([[review_record("1001", "review-1")]], 1))

    _, state = prepare_batch(config, output_root, make_client(session))

    assert state["runKey"] == "run-pending"
    assert session.calls[0]["json"] == pending_request


@pytest.mark.parametrize("status_code", [401, 403])
def test_auth_errors_include_status_url_and_never_token(status_code: int) -> None:
    session = FakeSession(
        [FakeResponse(status_code, {"code": 401, "message": "denied"}, text=TOKEN)]
    )
    client = make_client(session)

    with pytest.raises(MarketApiAuthError) as raised:
        client.get_batch("b1")

    message = str(raised.value)
    assert str(status_code) in message
    assert "http://monitor.test/skill/review-batches/b1" in message
    assert TOKEN not in message
    assert len(session.calls) == 1


def test_nonzero_envelope_code_is_an_error_and_redacts_token() -> None:
    session = FakeSession(
        [
            FakeResponse(
                200,
                {"code": 409001, "message": f"runKey conflict {TOKEN}", "data": None},
            )
        ]
    )
    client = make_client(session)

    with pytest.raises(MarketApiError) as raised:
        client.create_batch("run-1", make_config()["review"])

    assert "409001" in str(raised.value)
    assert "runKey conflict" in str(raised.value)
    assert "http://monitor.test/skill/review-batches" in str(raised.value)
    assert TOKEN not in str(raised.value)


def test_http_409_is_not_retried_and_contains_url_and_status() -> None:
    session = FakeSession([FakeResponse(409, text=f"conflict {TOKEN}")])
    client = make_client(session)

    with pytest.raises(MarketApiError) as raised:
        client.get_batch("b1")

    assert "HTTP 409" in str(raised.value)
    assert "http://monitor.test/skill/review-batches/b1" in str(raised.value)
    assert TOKEN not in str(raised.value)
    assert len(session.calls) == 1


def test_batch_json_never_persists_token(tmp_path: Path) -> None:
    record = review_record("1001", "review-1")
    batch = batch_data(total=1)
    batch["summaryMarkdown"] = f"echoed token {TOKEN}"
    session = FakeSession(
        [
            FakeResponse(200, envelope(batch)),
            FakeResponse(200, envelope(page_data([record], 1, 1, 50))),
        ]
    )

    batch_dir, _ = prepare_batch(
        make_config(), tmp_path / "batches", make_client(session)
    )

    state_text = (batch_dir / "batch.json").read_text(encoding="utf-8")
    assert TOKEN not in state_text
    assert "[REDACTED]" in state_text


def test_repeated_publish_puts_same_compact_evidence_without_changing_local_file(
    tmp_path: Path,
) -> None:
    item = {"reviewId": "review-1", "trade_id": "1001", "exportPrimaryKey": "1001"}
    batch_dir = make_local_batch(tmp_path, [item])
    write_review_files(batch_dir, "1001")
    evidence_file = batch_dir / "evidence" / "1001.json"
    original_bytes = evidence_file.read_bytes()
    original_hash = sha256_file(evidence_file)
    session = FakeSession(
        [FakeResponse(200, envelope()), FakeResponse(200, envelope())]
    )
    client = make_client(session)
    _, state = review_batch.load_batch_state(batch_dir)

    publish_one(client, "b1", batch_dir, state["items"][0])
    publish_one(client, "b1", batch_dir, state["items"][0])

    assert len(session.calls) == 2
    assert session.calls[0]["method"] == "PUT"
    assert session.calls[0]["url"].endswith("/b1/reviews/review-1/ai")
    assert session.calls[0]["json"] == session.calls[1]["json"]
    assert session.calls[0]["json"]["skillVersion"] == "ai-encryption-trade-review"
    assert session.calls[0]["json"]["promptVersion"] == "trade_review_v1"
    evidence = session.calls[0]["json"]["evidence"]
    assert evidence["trade"]["trade_id"] == "1001"
    assert evidence["unknown_root_field"] == {"keep": True}
    window = evidence["market_data"]["BTCUSDT"]["15m"]
    for field in CANDLE_WINDOW_FIELDS:
        assert field not in window
    assert window["queryRange"]["source"] == "requested"
    assert window["warnings"] == ["keep-warning"]
    assert window["cacheStatus"] == "complete"
    assert window["totalDuringBars"] == 1
    assert window["duringTruncated"] is False
    assert window["windowBoundaries"]["entryEventCandle"] == {
        "count": 1,
        "firstOpenTime": 1794183300000,
        "lastOpenTime": 1794183300000,
    }
    assert evidence["evidenceCompaction"] == {
        "version": 1,
        "originalEvidenceSha256": original_hash,
        "hashAlgorithm": "sha256-file-bytes",
    }
    assert evidence_file.read_bytes() == original_bytes
    assert sha256_file(evidence_file) == original_hash

    local_evidence = json.loads(evidence_file.read_text(encoding="utf-8"))
    local_window = local_evidence["market_data"]["BTCUSDT"]["15m"]
    assert local_window["entryEventCandle"]["open_time"] == 1794183300000
    assert local_window["exitEventCandle"]["open_time"] == 1794194100000
    assert local_window["during"][0]["close"] == 6
    assert "evidenceCompaction" not in local_evidence


def test_publish_all_continues_after_one_failure_and_cli_returns_nonzero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    items = [
        {"reviewId": "review-1", "trade_id": "1001"},
        {"reviewId": "review-2", "trade_id": "1002"},
    ]
    batch_dir = make_local_batch(tmp_path, items)
    write_review_files(batch_dir, "1001")
    write_review_files(batch_dir, "1002")
    session = FakeSession(
        [
            FakeResponse(400, text=f"bad report {TOKEN}"),
            FakeResponse(200, envelope()),
        ]
    )
    client = make_client(session)

    exit_code = run_cli(
        monkeypatch,
        client,
        ["publish", "--batch-dir", str(batch_dir), "--all"],
    )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert len(session.calls) == 2
    assert session.calls[0]["url"].endswith("/review-1/ai")
    assert session.calls[1]["url"].endswith("/review-2/ai")
    for call in session.calls:
        uploaded_window = call["json"]["evidence"]["market_data"]["BTCUSDT"]["15m"]
        for field in CANDLE_WINDOW_FIELDS:
            assert field not in uploaded_window
        assert call["json"]["evidence"]["evidenceCompaction"]["version"] == 1
    for trade_id in ("1001", "1002"):
        local_evidence = json.loads(
            (batch_dir / "evidence" / f"{trade_id}.json").read_text(encoding="utf-8")
        )
        local_window = local_evidence["market_data"]["BTCUSDT"]["15m"]
        assert local_window["entryEventCandle"]["open_time"] == 1794183300000
        assert local_window["exitEventCandle"]["open_time"] == 1794194100000
    assert "Published: 1" in captured.out
    assert "failed: 1" in captured.out
    assert TOKEN not in captured.err
    assert TOKEN not in captured.out


@pytest.mark.parametrize(
    ("evidence_payload", "expected_error"),
    [
        ([], "JSON 根节点必须是对象"),
        ({"trade": None}, "evidence.trade 必须是对象"),
        ({"trade": {"trade_id": "9999"}}, "必须与导出主键一致"),
        ({"trade": {"trade_id": 1001}}, "必须与导出主键一致"),
    ],
)
def test_evidence_validation_rejects_non_object_or_wrong_trade(
    tmp_path: Path, evidence_payload: Any, expected_error: str
) -> None:
    item = {"reviewId": "review-1", "trade_id": "1001"}
    batch_dir = make_local_batch(tmp_path, [item])
    (batch_dir / "reports" / "1001.md").write_text("# report", encoding="utf-8")
    (batch_dir / "evidence" / "1001.json").write_text(
        json.dumps(evidence_payload), encoding="utf-8"
    )
    session = FakeSession([])
    client = make_client(session)

    with pytest.raises(
        (review_batch.ReviewBatchError, MarketApiError, ValueError),
        match=expected_error,
    ):
        publish_one(client, "b1", batch_dir, item)

    assert session.calls == []


def test_failure_command_truncates_and_redacts_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = {"reviewId": "review-1", "trade_id": "1001"}
    batch_dir = make_local_batch(tmp_path, [item])
    session = FakeSession([FakeResponse(200, envelope())])
    client = make_client(session)
    message = f"prefix {TOKEN} " + "x" * 2100

    exit_code = run_cli(
        monkeypatch,
        client,
        [
            "failure",
            "--batch-dir",
            str(batch_dir),
            "--trade-id",
            "1001",
            "--message",
            message,
        ],
    )

    assert exit_code == 0
    body = session.calls[0]["json"]
    assert session.calls[0]["method"] == "POST"
    assert session.calls[0]["url"].endswith("/review-1/failure")
    assert len(body["errorMessage"]) <= 2000
    assert TOKEN not in body["errorMessage"]
    assert "[REDACTED]" in body["errorMessage"]


def test_truncate_error_message_uses_2000_character_limit() -> None:
    assert len(truncate_error_message("x" * 2500)) == 2000


def test_summary_command_puts_full_local_markdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    batch_dir = make_local_batch(tmp_path, [])
    summary = "# 批次总结\n\n覆盖全部 2 笔仓位，其中 1 笔缺行情、1 笔失败。\n"
    (batch_dir / "summary.md").write_text(summary, encoding="utf-8")
    session = FakeSession([FakeResponse(200, envelope())])
    client = make_client(session)

    exit_code = run_cli(monkeypatch, client, ["summary", "--batch-dir", str(batch_dir)])

    assert exit_code == 0
    assert session.calls[0]["method"] == "PUT"
    assert session.calls[0]["url"].endswith("/b1/summary")
    assert session.calls[0]["json"] == {"summaryMarkdown": summary}


def test_empty_summary_is_rejected_without_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    batch_dir = make_local_batch(tmp_path, [])
    (batch_dir / "summary.md").write_text("  \n", encoding="utf-8")
    session = FakeSession([])
    client = make_client(session)

    exit_code = run_cli(monkeypatch, client, ["summary", "--batch-dir", str(batch_dir)])

    assert exit_code == 1
    assert session.calls == []
