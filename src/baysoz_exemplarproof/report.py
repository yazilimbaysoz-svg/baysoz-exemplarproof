"""Deterministic text, JSON and SARIF 2.1.0 renderers.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

import json
from typing import Any

from ._meta import (
    PROJECT_NAME,
    PROJECT_URL,
    REPORT_SCHEMA,
    SARIF_SCHEMA,
    SARIF_VERSION,
    VENDOR,
    VENDOR_EMAIL,
    __version__,
    attribution,
)
from .model import Analysis, Finding
from .rules import RULES

_BY_ID = {rule.id: rule for rule in RULES}
_LEVEL = {"error": "error", "warning": "warning", "note": "note"}


def tool_info() -> dict[str, Any]:
    return {
        "name": PROJECT_NAME,
        "version": __version__,
        "vendor": VENDOR,
        "email": VENDOR_EMAIL,
        "url": PROJECT_URL,
        "attribution": attribution(),
    }


def build_summary(analysis: Analysis) -> dict[str, Any]:
    dataset = analysis.dataset
    counts = analysis.severity_counts()
    return {
        "status": analysis.status(),
        "fail_on": analysis.fail_on,
        "findings_total": len(analysis.findings),
        "by_severity": counts,
        "by_rule": analysis.rule_counts(),
        "ignored_rules": analysis.ignored,
        "inputs": {
            "files": list(dataset.files_scanned),
            "metrics": dataset.metrics_scanned,
            "samples": dataset.samples_scanned,
            "exemplars": len(dataset.exemplars),
            "traces": len(dataset.spans_by_trace),
            "spans": dataset.spans_scanned,
        },
    }


def render(analysis: Analysis, fmt: str) -> str:
    if fmt == "text":
        return render_text(analysis)
    if fmt == "json":
        return render_json(analysis)
    if fmt == "sarif":
        return render_sarif(analysis)
    raise ValueError(f"unknown output format: {fmt}")


def render_text(analysis: Analysis) -> str:
    dataset = analysis.dataset
    lines = [
        f"{PROJECT_NAME} {__version__} — {attribution()}",
        "Offline exemplar integrity and metric-to-trace link oracle",
        "",
        f"Inputs : {len(dataset.files_scanned)} file(s) · {dataset.metrics_scanned} metric(s) · "
        f"{dataset.samples_scanned} sample(s) · {len(dataset.exemplars)} exemplar(s) · "
        f"{len(dataset.spans_by_trace)} trace(s) · {dataset.spans_scanned} span(s)",
        f"Policy : fail-on={analysis.fail_on} · "
        f"max-age={_policy_number(analysis, 'max_exemplar_age_s'):g}s · "
        f"bucket-bounds={_on_off(bool(_policy(analysis, 'check_bucket_bounds')))} · "
        f"trace-links={_on_off(bool(_policy(analysis, 'check_trace_links')))}",
    ]
    if analysis.ignored:
        lines.append(f"Ignored: {', '.join(analysis.ignored)}")
    lines.append("")
    if analysis.findings:
        lines.append(f"FINDINGS ({len(analysis.findings)})")
        for finding in analysis.findings:
            rule = _BY_ID.get(finding.rule_id)
            name = rule.name if rule is not None else finding.rule_id
            location = f"{finding.location.uri}:{finding.location.line}:{finding.location.column}"
            lines.append(f"[{finding.severity.value.upper()}] {finding.rule_id} {name}")
            lines.append(f"  at {location}")
            if finding.metric or finding.series:
                lines.append(f"  metric {finding.metric or 'unknown'}  series {finding.series}")
            lines.append(f"  {finding.message}")
    else:
        lines.append("No exemplar integrity findings.")
    counts = analysis.severity_counts()
    lines.extend(
        [
            "",
            f"Summary: {counts['error']} error(s), {counts['warning']} warning(s), "
            f"{counts['note']} note(s) — {len(analysis.findings)} finding(s)",
            f"Result : {analysis.status().upper()} (fail-on={analysis.fail_on})  •  "
            f"{attribution()}",
        ]
    )
    return "\n".join(lines) + "\n"


def render_json(analysis: Analysis) -> str:
    payload = {
        "schema": REPORT_SCHEMA,
        "tool": tool_info(),
        "summary": build_summary(analysis),
        "policy": analysis.policy,
        "findings": [_finding_json(finding) for finding in analysis.findings],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _finding_json(finding: Finding) -> dict[str, Any]:
    rule = _BY_ID.get(finding.rule_id)
    return {
        "rule": {
            "id": finding.rule_id,
            "name": rule.name if rule is not None else finding.rule_id,
        },
        "severity": finding.severity.value,
        "message": finding.message,
        "location": {
            "uri": finding.location.uri,
            "line": finding.location.line,
            "column": finding.location.column,
        },
        "metric": finding.metric,
        "series": finding.series,
        "properties": finding.properties,
        "fingerprint": finding.fingerprint,
    }


def render_sarif(analysis: Analysis) -> str:
    triggered = sorted({finding.rule_id for finding in analysis.findings})
    index = {rule_id: position for position, rule_id in enumerate(triggered)}
    rules = [_sarif_rule(rule_id) for rule_id in triggered]
    results = [_sarif_result(finding, index[finding.rule_id]) for finding in analysis.findings]
    payload = {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": PROJECT_NAME,
                        "version": __version__,
                        "informationUri": PROJECT_URL,
                        "organization": VENDOR,
                        "rules": rules,
                    }
                },
                "automationDetails": {"id": f"{PROJECT_NAME}/{__version__}"},
                "invocations": [
                    {
                        "executionSuccessful": True,
                        "toolExecutionNotifications": [],
                        "properties": {
                            "vendor": attribution(),
                            "failOn": analysis.fail_on,
                            "status": analysis.status(),
                        },
                    }
                ],
                "results": results,
                "properties": {
                    "vendor": attribution(),
                    "reportSchema": REPORT_SCHEMA,
                    "findingsTotal": len(analysis.findings),
                },
            }
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _sarif_rule(rule_id: str) -> dict[str, Any]:
    rule = _BY_ID[rule_id]
    return {
        "id": rule.id,
        "name": rule.name,
        "shortDescription": {"text": rule.short},
        "fullDescription": {"text": rule.description},
        "helpUri": PROJECT_URL,
        "defaultConfiguration": {"level": _LEVEL[rule.severity.value]},
        "properties": {
            "tags": list(rule.tags),
            "vendor": attribution(),
        },
    }


def _sarif_result(finding: Finding, rule_index: int) -> dict[str, Any]:
    properties: dict[str, Any] = {
        "metric": finding.metric,
        "series": finding.series,
    }
    for key, value in finding.properties.items():
        if value is not None:
            properties[key] = value
    return {
        "ruleId": finding.rule_id,
        "ruleIndex": rule_index,
        "level": _LEVEL[finding.severity.value],
        "message": {"text": finding.message},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": finding.location.uri},
                    "region": {
                        "startLine": max(1, finding.location.line),
                        "startColumn": max(1, finding.location.column),
                    },
                }
            }
        ],
        "partialFingerprints": {"baysozExemplarProof/v1": finding.fingerprint},
        "properties": properties,
    }


def _on_off(value: bool) -> str:
    return "on" if value else "off"


def _policy(analysis: Analysis, key: str) -> Any:
    return analysis.policy.get(key, "")


def _policy_number(analysis: Analysis, key: str) -> float:
    try:
        return float(analysis.policy.get(key, 0.0))
    except (TypeError, ValueError):
        return 0.0
