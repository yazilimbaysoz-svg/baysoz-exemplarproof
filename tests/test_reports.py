"""Report renderer tests. Baysöz Labs <baysozlabs@proton.me>."""

from __future__ import annotations

import json

import pytest

from baysoz_exemplarproof.config import Config
from baysoz_exemplarproof.model import Analysis
from baysoz_exemplarproof.promtext import parse_prometheus_text
from baysoz_exemplarproof.report import (
    build_summary,
    render,
    render_json,
    render_sarif,
    render_text,
    tool_info,
)
from baysoz_exemplarproof.rules import analyze

from .helpers import (
    ATTRIBUTION,
    BASE_MS,
    EX_MS,
    SPAN_1,
    TRACE_1,
)

BAD_PROM = "\n".join(
    [
        "# TYPE c counter",
        f'c_total 1 {BASE_MS} # {{trace_id="BAD",span_id="{SPAN_1}"}} 1 {EX_MS}',
    ]
)

CLEAN_PROM = "\n".join(
    [
        "# TYPE c counter",
        f'c_total 1 {BASE_MS} # {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 {EX_MS}',
    ]
)


def _analysis(text: str) -> Analysis:
    return analyze(parse_prometheus_text(text, "input.prom"), Config())


def test_tool_info_attributes_vendor() -> None:
    info = tool_info()
    assert info["vendor"] == "Baysöz Labs"
    assert info["email"] == "baysozlabs@proton.me"
    assert info["attribution"] == ATTRIBUTION


def test_text_clean_mentions_vendor_and_pass() -> None:
    output = render_text(_analysis(CLEAN_PROM))
    assert ATTRIBUTION in output
    assert "No exemplar integrity findings." in output
    assert "Result : PASS" in output


def test_text_bad_mentions_fail_and_rule() -> None:
    output = render_text(_analysis(BAD_PROM))
    assert "Result : FAIL" in output
    assert "EXM001" in output
    assert "invalid-trace-id" in output


def test_json_clean_contract() -> None:
    payload = json.loads(render_json(_analysis(CLEAN_PROM)))
    assert payload["schema"] == "baysoz-exemplarproof/report/v1"
    assert payload["tool"]["vendor"] == "Baysöz Labs"
    assert payload["summary"]["status"] == "pass"
    assert payload["findings"] == []
    assert payload["policy"]["fail_on"] == "error"


def test_json_bad_finding_fields() -> None:
    payload = json.loads(render_json(_analysis(BAD_PROM)))
    finding = payload["findings"][0]
    assert finding["rule"]["id"] == "EXM001"
    assert finding["severity"] == "error"
    assert finding["location"]["uri"] == "input.prom"
    assert len(finding["fingerprint"]) == 32
    assert payload["summary"]["by_severity"]["error"] == 1


def test_sarif_contract_and_rule_index() -> None:
    payload = json.loads(render_sarif(_analysis(BAD_PROM)))
    assert payload["version"] == "2.1.0"
    run = payload["runs"][0]
    assert run["tool"]["driver"]["name"] == "baysoz-exemplarproof"
    assert run["tool"]["driver"]["organization"] == "Baysöz Labs"
    assert len(run["tool"]["driver"]["rules"]) == 1
    result = run["results"][0]
    assert result["ruleId"] == "EXM001"
    assert result["ruleIndex"] == 0
    assert result["level"] == "error"
    assert result["locations"][0]["physicalLocation"]["region"]["startLine"] >= 1
    assert result["partialFingerprints"]["baysozExemplarProof/v1"]


def test_sarif_clean_has_empty_rules_and_results() -> None:
    payload = json.loads(render_sarif(_analysis(CLEAN_PROM)))
    run = payload["runs"][0]
    assert run["tool"]["driver"]["rules"] == []
    assert run["results"] == []


def test_rendering_is_deterministic() -> None:
    first = _analysis(BAD_PROM)
    second = _analysis(BAD_PROM)
    assert render_json(first) == render_json(second)
    assert render_sarif(first) == render_sarif(second)
    assert render_text(first) == render_text(second)


def test_fingerprint_is_stable_and_distinct() -> None:
    one = _analysis(BAD_PROM).findings[0].fingerprint
    two = _analysis(BAD_PROM).findings[0].fingerprint
    other = _analysis(BAD_PROM.replace('"BAD"', '"ALSOBAD"')).findings[0].fingerprint
    assert one == two
    assert one != other


def test_render_dispatches_and_rejects_unknown_format() -> None:
    analysis = _analysis(CLEAN_PROM)
    assert render(analysis, "text") == render_text(analysis)
    with pytest.raises(ValueError):
        render(analysis, "yaml")


def test_summary_counts() -> None:
    summary = build_summary(_analysis(BAD_PROM))
    assert summary["findings_total"] == 1
    assert summary["by_rule"] == {"EXM001": 1}
    assert summary["inputs"]["exemplars"] == 1
    assert summary["status"] == "fail"
