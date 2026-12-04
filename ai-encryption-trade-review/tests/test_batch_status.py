from __future__ import annotations

import json

from batch_status import collect_status, extract_conclusion, write_status
from review_batch import evidence_path, report_path


def state() -> dict:
    return {
        "batch": {"id": "batch-1"},
        "items": [
            {"trade_id": "1", "symbol": "BTCUSDT"},
            {"trade_id": "2", "symbol": "SOXLUSDT"},
            {"trade_id": "3", "symbol": "SKHYNIXUSDT"},
        ],
    }


def full_report(trade_id: str) -> str:
    return f"""# Review {trade_id}

## 5. 平仓合理性
details that should not be copied.

## 6. 复盘结论
| 维度 | 评价 |
|---|---|
| 开仓 | 合理 |

主要做对的事情：遵守计划。
置信度：中，因为缺少逐笔成交。

## 7. 信息来源
https://example.com/source
"""


def test_collect_status_classifies_reports_and_evidence(tmp_path):
    current_state = state()
    report_path(tmp_path, "1").parent.mkdir(parents=True, exist_ok=True)
    report_path(tmp_path, "1").write_text(full_report("1"), encoding="utf-8")
    report_path(tmp_path, "2").parent.mkdir(parents=True, exist_ok=True)
    report_path(tmp_path, "2").write_text("   ", encoding="utf-8")
    report_path(tmp_path, "3").write_text("只有正文，没有结论章节", encoding="utf-8")
    evidence_path(tmp_path, "1").parent.mkdir(parents=True, exist_ok=True)
    evidence_path(tmp_path, "1").write_text("{}", encoding="utf-8")
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "manifest.json").write_text(
        json.dumps([{"tradeId": "1", "status": "ok"}]),
        encoding="utf-8",
    )

    status = collect_status(tmp_path, current_state)

    assert status["total"] == 3
    assert status["reports_ready"] == 1
    assert status["reports_empty"] == ["2"]
    assert status["conclusion_missing"] == ["3"]
    assert status["reports_missing"] == []
    assert status["missing_evidence"] == ["2", "3"]
    assert status["market_status_counts"] == {"ok": 1, "missing": 2}


def test_write_status_outputs_markdown_and_conclusions_only(tmp_path):
    current_state = state()
    report_path(tmp_path, "1").parent.mkdir(parents=True, exist_ok=True)
    report_path(tmp_path, "1").write_text(full_report("1"), encoding="utf-8")
    report_path(tmp_path, "2").write_text("", encoding="utf-8")
    report_path(tmp_path, "3").write_text("no conclusion", encoding="utf-8")

    status = collect_status(tmp_path, current_state)
    write_status(tmp_path, status)

    persisted = json.loads((tmp_path / "status.json").read_text())
    assert persisted["status_version"] == 1
    status_markdown = (tmp_path / "status.md").read_text(encoding="utf-8")
    assert "reports_ready" in status_markdown
    assert "conclusion_missing" in status_markdown
    conclusions = (tmp_path / "report_conclusions.md").read_text(encoding="utf-8")
    assert "遵守计划" in conclusions
    assert "https://example.com/source" not in conclusions
    assert "details that should not be copied" not in conclusions


def test_extract_conclusion_supports_prompt_heading_and_stops_at_sources():
    markdown = """## 前文
text
### E. 复盘结论
- 开仓合理
- 置信度：高
## 信息来源
source
"""

    conclusion, complete = extract_conclusion(markdown)

    assert "开仓合理" in conclusion
    assert "信息来源" not in conclusion
    assert complete is True


def test_extract_conclusion_stops_at_nested_source_heading():
    markdown = """## 6. 复盘结论
- 开仓合理
- 置信度：高
### 7. 信息来源
https://example.com/should-not-be-included
"""

    conclusion, complete = extract_conclusion(markdown)

    assert complete is True
    assert "example.com" not in conclusion
    assert "信息来源" not in conclusion


def test_collect_status_records_missing_report_file(tmp_path):
    current_state = state()

    status = collect_status(tmp_path, current_state)

    assert status["reports_missing"] == ["1", "2", "3"]
    assert status["reports_ready"] == 0
