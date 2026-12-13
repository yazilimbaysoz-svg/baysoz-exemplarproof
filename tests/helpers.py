"""Shared deterministic fixtures for the test suite.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
from typing import Any

TRACE_1 = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACE_2 = "4bf92f3577b34da6a3ce929d0e0e4737"
TRACE_3 = "4bf92f3577b34da6a3ce929d0e0e4739"
SPAN_1 = "00f067aa0ba902b7"
SPAN_2 = "00f067aa0ba902b8"
SPAN_ABSENT = "00f067aa0ba902b1"
BASE_NS = 1_767_225_600_000_000_000
EX_NS = BASE_NS - 1_000_000_000
BASE_MS = BASE_NS // 1_000_000
EX_MS = BASE_MS - 1000

ATTRIBUTION = "Baysöz Labs <baysozlabs@proton.me>"


def write(tmp_path: Path, name: str, text: str) -> str:
    path = Path(tmp_path) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return str(path)


def run_cli(args: list[str]) -> tuple[int, str, str]:
    from baysoz_exemplarproof.cli import main

    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


def exemplar(
    trace_id: str | None = TRACE_1,
    span_id: str | None = SPAN_1,
    value: float | str | None = 0.05,
    time_ns: int = EX_NS,
    filtered: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {"timeUnixNano": str(time_ns)}
    if value is not None:
        item["asDouble"] = value
    if trace_id is not None:
        item["traceId"] = trace_id
    if span_id is not None:
        item["spanId"] = span_id
    if filtered is not None:
        item["filteredAttributes"] = filtered
    return item


def attributes(**pairs: str) -> list[dict[str, Any]]:
    return [{"key": key, "value": {"stringValue": value}} for key, value in pairs.items()]


def hist_point(
    exemplars: list[dict[str, Any]] | None = None,
    bounds: tuple[float, ...] = (0.1, 1.0),
    counts: tuple[int, ...] = (2, 3, 0),
    time_ns: int = BASE_NS,
    labels: dict[str, str] | None = None,
) -> dict[str, Any]:
    point: dict[str, Any] = {
        "timeUnixNano": str(time_ns),
        "count": str(sum(counts)),
        "sum": 1.5,
        "bucketCounts": [str(count) for count in counts],
        "explicitBounds": list(bounds),
    }
    if labels:
        point["attributes"] = attributes(**labels)
    if exemplars is not None:
        point["exemplars"] = exemplars
    return point


def sum_point(
    exemplars: list[dict[str, Any]] | None = None,
    time_ns: int = BASE_NS,
    labels: dict[str, str] | None = None,
) -> dict[str, Any]:
    point: dict[str, Any] = {"timeUnixNano": str(time_ns), "asInt": "42"}
    if labels:
        point["attributes"] = attributes(**labels)
    if exemplars is not None:
        point["exemplars"] = exemplars
    return point


def hist_metric(name: str, points: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "name": name,
        "histogram": {"aggregationTemporality": 2, "dataPoints": points},
    }


def sum_metric(name: str, points: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "name": name,
        "sum": {"aggregationTemporality": 2, "isMonotonic": True, "dataPoints": points},
    }


def otlp_text(metrics: list[dict[str, Any]]) -> str:
    document = {
        "_attribution": ATTRIBUTION,
        "resourceMetrics": [
            {
                "resource": {"attributes": attributes(**{"service.name": "test"})},
                "scopeMetrics": [{"scope": {"name": "tests"}, "metrics": metrics}],
            }
        ],
    }
    return json.dumps(document)


def span(
    trace_id: str = TRACE_1,
    span_id: str = SPAN_1,
    start_ns: int = EX_NS,
    end_ns: int = EX_NS + 1_500_000_000,
    name: str = "op",
) -> dict[str, Any]:
    return {
        "traceId": trace_id,
        "spanId": span_id,
        "name": name,
        "kind": 2,
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(end_ns),
        "status": {"code": 1},
    }


def traces_text(spans: list[dict[str, Any]]) -> str:
    document = {
        "_attribution": ATTRIBUTION,
        "resourceSpans": [
            {
                "resource": {"attributes": attributes(**{"service.name": "test"})},
                "scopeSpans": [{"scope": {"name": "tests"}, "spans": spans}],
            }
        ],
    }
    return json.dumps(document)
