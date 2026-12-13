"""OTLP JSON metrics parser.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Mapping
from typing import Any

from .errors import InputError
from .model import Dataset, Exemplar, Location, ParseIssue, Severity
from .util import (
    LineLocator,
    attribute_pairs,
    clean_id,
    load_json,
    series_key,
    to_ns,
)


def parse_otlp_metrics(text: str, uri: str) -> Dataset:
    """Parse an OTLP/JSON metrics export into a normalised Dataset."""

    document = load_json(text, uri)
    resources = _resources(document, uri)
    dataset = Dataset(files_scanned=[uri])
    locator = LineLocator(text)
    for resource in resources:
        if not isinstance(resource, Mapping):
            continue
        for scope in _items(resource, "scopeMetrics", "scope_metrics"):
            if not isinstance(scope, Mapping):
                continue
            for metric in _items(scope, "metrics"):
                if isinstance(metric, Mapping):
                    _parse_metric(metric, uri, locator, dataset)
    return dataset


def _resources(document: Any, uri: str) -> list[Any]:
    if isinstance(document, list):
        for item in document:
            if not isinstance(item, Mapping):
                continue
            has_traces = "resourceSpans" in item or "resource_spans" in item
            has_metrics = "scopeMetrics" in item or "scope_metrics" in item
            if has_traces and not has_metrics:
                raise InputError(f"{uri}: this is a traces document; pass it with --traces")
        return document
    if not isinstance(document, Mapping):
        raise InputError(f"{uri}: OTLP metrics document must be a JSON object or array")
    for key in ("resourceMetrics", "resource_metrics"):
        if key in document:
            value = document[key]
            if isinstance(value, list):
                return value
            raise InputError(f"{uri}: {key} must be an array")
    if "resourceSpans" in document or "resource_spans" in document:
        raise InputError(f"{uri}: this is a traces document; pass it with --traces")
    raise InputError(f"{uri}: missing resourceMetrics/resource_metrics envelope")


def _items(parent: Mapping[str, Any], *keys: str) -> list[Any]:
    for key in keys:
        value = parent.get(key)
        if isinstance(value, list):
            return value
    return []


def _first(parent: Mapping[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in parent:
            return parent[key]
    return default


def _parse_metric(
    metric: Mapping[str, Any], uri: str, locator: LineLocator, dataset: Dataset
) -> None:
    name = str(metric.get("name", "")).strip()
    if not name:
        dataset.diagnostics.append(
            ParseIssue(Severity.WARNING, "metric is missing a name", Location(uri))
        )
        return
    kind, payload = _metric_kind(metric)
    dataset.metric_kinds[name] = kind
    dataset.metrics_scanned += 1
    if kind == "unknown":
        dataset.diagnostics.append(
            ParseIssue(
                Severity.WARNING,
                f"metric {name!r} has no recognised data type",
                Location(uri, *locator.locate(name)),
            )
        )
        return
    for point in _items(payload, "dataPoints", "data_points"):
        if not isinstance(point, Mapping):
            continue
        _parse_point(name, kind, point, uri, locator, dataset)


def _metric_kind(metric: Mapping[str, Any]) -> tuple[str, Mapping[str, Any]]:
    sum_payload = _first(metric, "sum")
    if isinstance(sum_payload, Mapping):
        monotonic = _as_bool(_first(sum_payload, "isMonotonic", "is_monotonic", default=False))
        return ("counter" if monotonic else "sum", sum_payload)
    for key, kind in (
        ("gauge", "gauge"),
        ("histogram", "histogram"),
        ("exponentialHistogram", "exponential_histogram"),
        ("exponential_histogram", "exponential_histogram"),
        ("summary", "summary"),
    ):
        payload = _first(metric, key)
        if isinstance(payload, Mapping):
            return (kind, payload)
    return ("unknown", {})


def _parse_point(
    name: str,
    kind: str,
    point: Mapping[str, Any],
    uri: str,
    locator: LineLocator,
    dataset: Dataset,
) -> None:
    dataset.samples_scanned += 1
    labels = attribute_pairs(point.get("attributes", []))
    dataset.metric_label_names.setdefault(name, set()).update(key for key, _ in labels)
    sample_ts = to_ns(_first(point, "timeUnixNano", "time_unix_nano"))
    bounds: list[float] = []
    if kind == "histogram":
        bounds, bounds_issue = _bounds(point)
        if bounds_issue is not None:
            dataset.diagnostics.append(
                ParseIssue(
                    Severity.WARNING,
                    f"metric {name}: {bounds_issue}",
                    Location(uri, *locator.locate(name)),
                )
            )
    # OTLP bucketCounts are per-bucket, not cumulative, so there is no
    # monotonicity invariant to enforce the way there is for Prometheus text.
    bucket_monotonic = None
    base_series = series_key(name, labels)
    exemplars = point.get("exemplars", [])
    if not isinstance(exemplars, list):
        dataset.diagnostics.append(
            ParseIssue(
                Severity.WARNING,
                f"metric {name}: exemplars is not an array",
                Location(uri, *locator.locate(name)),
            )
        )
        return
    for raw in exemplars:
        if not isinstance(raw, Mapping):
            continue
        exemplar = _build_exemplar(
            name,
            kind,
            labels,
            base_series,
            raw,
            sample_ts,
            bounds,
            bucket_monotonic,
            uri,
            locator,
        )
        dataset.exemplars.append(exemplar)


def _bounds(point: Mapping[str, Any]) -> tuple[list[float], str | None]:
    raw = _first(point, "explicitBounds", "explicit_bounds", default=[])
    if raw is None or raw == []:
        return [], None
    if not isinstance(raw, list):
        return [], "explicitBounds is not an array"
    bounds: list[float] = []
    for item in raw:
        try:
            number = float(item)
        except (TypeError, ValueError, OverflowError):
            return [], "explicitBounds contains a non-numeric value"
        if not math.isfinite(number):
            return [], "explicitBounds contains a non-finite value"
        bounds.append(number)
    if any(left >= right for left, right in zip(bounds, bounds[1:], strict=False)):
        return [], "explicitBounds must be strictly increasing"
    return bounds, None


def _build_exemplar(
    name: str,
    kind: str,
    labels: tuple[tuple[str, str], ...],
    base_series: str,
    raw: Mapping[str, Any],
    sample_ts: int | None,
    bounds: list[float],
    bucket_monotonic: bool | None,
    uri: str,
    locator: LineLocator,
) -> Exemplar:
    trace_id = clean_id(_first(raw, "traceId", "trace_id"))
    span_id = clean_id(_first(raw, "spanId", "span_id"))
    value = _exemplar_value(raw)
    timestamp = to_ns(_first(raw, "timeUnixNano", "time_unix_nano"))
    filtered = attribute_pairs(_first(raw, "filteredAttributes", "filtered_attributes", default=[]))
    bucket_le: float | None = None
    bucket_prev: float | None = None
    if kind == "histogram" and bounds and value is not None and math.isfinite(value):
        bucket_le, bucket_prev = _bucket_for(value, bounds)
    return Exemplar(
        metric_name=name,
        metric_kind=kind,
        series_labels=labels,
        labels=filtered,
        value=value,
        timestamp_ns=timestamp,
        trace_id=trace_id,
        span_id=span_id,
        sample_timestamp_ns=sample_ts,
        origin="otlp",
        location=Location(uri, *locator.locate(trace_id or name)),
        bucket_le=bucket_le,
        bucket_prev_le=bucket_prev,
        bucket_monotonic=bucket_monotonic,
    )


def _bucket_for(value: float, bounds: list[float]) -> tuple[float, float]:
    index = bisect.bisect_left(bounds, value)
    upper = bounds[index] if index < len(bounds) else math.inf
    lower = bounds[index - 1] if index > 0 else -math.inf
    return (upper, lower)


def _exemplar_value(raw: Mapping[str, Any]) -> float | None:
    for key in ("asDouble", "as_double"):
        if key in raw:
            try:
                return float(raw[key])
            except (TypeError, ValueError):
                return None
    for key in ("asInt", "as_int"):
        if key in raw:
            try:
                return float(int(raw[key]))
            except (TypeError, ValueError, OverflowError):
                return None
    return None


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in {"", "0", "false", "no", "off"}
    return bool(value)
