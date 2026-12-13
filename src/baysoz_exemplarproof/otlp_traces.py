"""OTLP JSON traces parser for exemplar link verification.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .errors import InputError
from .model import Dataset, Span
from .util import attribute_pairs, clean_id, load_json, to_ns


def parse_otlp_traces(text: str, uri: str) -> Dataset:
    """Parse an OTLP/JSON traces export into a Dataset of indexed spans."""

    document = load_json(text, uri)
    resources = _resources(document, uri)
    dataset = Dataset(files_scanned=[uri], trace_inputs=1)
    for resource in resources:
        if not isinstance(resource, Mapping):
            continue
        service = _service_name(resource)
        for scope in _items(resource, "scopeSpans", "scope_spans"):
            if not isinstance(scope, Mapping):
                continue
            for span in _items(scope, "spans"):
                if isinstance(span, Mapping):
                    _parse_span(span, service, dataset)
    dataset.traces_scanned = len(dataset.spans_by_trace)
    return dataset


def _resources(document: Any, uri: str) -> list[Any]:
    if isinstance(document, list):
        for item in document:
            if not isinstance(item, Mapping):
                continue
            has_metrics = "resourceMetrics" in item or "resource_metrics" in item
            has_traces = "resourceSpans" in item or "resource_spans" in item
            if has_metrics and not has_traces:
                raise InputError(f"{uri}: this is a metrics document; pass it as a scan input")
        return document
    if not isinstance(document, Mapping):
        raise InputError(f"{uri}: OTLP traces document must be a JSON object or array")
    for key in ("resourceSpans", "resource_spans"):
        if key in document:
            value = document[key]
            if isinstance(value, list):
                return value
            raise InputError(f"{uri}: {key} must be an array")
    if "resourceMetrics" in document or "resource_metrics" in document:
        raise InputError(f"{uri}: this is a metrics document; pass it as a scan input")
    raise InputError(f"{uri}: missing resourceSpans/resource_spans envelope")


def _items(parent: Mapping[str, Any], *keys: str) -> list[Any]:
    for key in keys:
        value = parent.get(key)
        if isinstance(value, list):
            return value
    return []


def _service_name(resource_spans: Mapping[str, Any]) -> str:
    resource = resource_spans.get("resource", {})
    if not isinstance(resource, Mapping):
        return ""
    pairs = dict(attribute_pairs(resource.get("attributes", [])))
    return pairs.get("service.name", "")


def _parse_span(span: Mapping[str, Any], service: str, dataset: Dataset) -> None:
    trace_id = clean_id(span.get("traceId") or span.get("trace_id"))
    span_id = clean_id(span.get("spanId") or span.get("span_id"))
    if not trace_id or not span_id:
        return
    dataset.spans_scanned += 1
    normalised = Span(
        trace_id=trace_id,
        span_id=span_id,
        name=str(span.get("name", "")),
        parent_span_id=clean_id(span.get("parentSpanId") or span.get("parent_span_id")),
        start_ns=to_ns(span.get("startTimeUnixNano") or span.get("start_time_unix_nano")),
        end_ns=to_ns(span.get("endTimeUnixNano") or span.get("end_time_unix_nano")),
        service=service,
    )
    dataset.spans_by_trace.setdefault(trace_id, {})[span_id] = normalised
