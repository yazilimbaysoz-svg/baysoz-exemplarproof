"""Parser conformance tests. Baysöz Labs <baysozlabs@proton.me>."""

from __future__ import annotations

import json

import pytest

from baysoz_exemplarproof.errors import InputError
from baysoz_exemplarproof.otlp_metrics import parse_otlp_metrics
from baysoz_exemplarproof.otlp_traces import parse_otlp_traces
from baysoz_exemplarproof.promtext import parse_prometheus_text

from .helpers import (
    BASE_MS,
    BASE_NS,
    EX_MS,
    EX_NS,
    SPAN_1,
    TRACE_1,
    attributes,
    exemplar,
    hist_metric,
    hist_point,
    otlp_text,
    span,
    traces_text,
)


def test_otlp_camel_case_parses_histogram_exemplar() -> None:
    text = otlp_text([hist_metric("latency", [hist_point([exemplar()])])])
    dataset = parse_otlp_metrics(text, "metrics.json")
    assert len(dataset.exemplars) == 1
    item = dataset.exemplars[0]
    assert item.metric_name == "latency"
    assert item.metric_kind == "histogram"
    assert item.trace_id == TRACE_1
    assert item.span_id == SPAN_1
    assert item.timestamp_ns == EX_NS
    assert item.sample_timestamp_ns == BASE_NS
    assert item.bucket_le == 0.1
    assert item.bucket_prev_le == float("-inf")
    assert dataset.metrics_scanned == 1
    assert dataset.samples_scanned == 1


def test_otlp_snake_case_is_accepted() -> None:
    document = {
        "resource_metrics": [
            {
                "scope_metrics": [
                    {
                        "metrics": [
                            {
                                "name": "latency",
                                "histogram": {
                                    "data_points": [
                                        {
                                            "time_unix_nano": str(BASE_NS),
                                            "explicit_bounds": [0.1, 1.0],
                                            "bucket_counts": ["1", "1"],
                                            "exemplars": [
                                                {
                                                    "time_unix_nano": str(EX_NS),
                                                    "as_double": 0.05,
                                                    "trace_id": TRACE_1,
                                                    "span_id": SPAN_1,
                                                    "filtered_attributes": [
                                                        {
                                                            "key": "route",
                                                            "value": {"string_value": "/a"},
                                                        }
                                                    ],
                                                }
                                            ],
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                ]
            }
        ]
    }
    dataset = parse_otlp_metrics(json.dumps(document), "snake.json")
    item = dataset.exemplars[0]
    assert item.trace_id == TRACE_1
    assert dict(item.labels) == {"route": "/a"}


def test_otlp_histogram_bucket_mapping_for_top_bucket() -> None:
    text = otlp_text(
        [
            hist_metric(
                "latency",
                [hist_point([exemplar(value=5.0)], bounds=(0.1, 1.0), counts=(1, 1, 1))],
            )
        ]
    )
    item = parse_otlp_metrics(text, "metrics.json").exemplars[0]
    assert item.bucket_le == float("inf")
    assert item.bucket_prev_le == 1.0


def test_otlp_exponential_histogram_is_accepted_without_bounds() -> None:
    metric = {
        "name": "batch",
        "exponentialHistogram": {
            "dataPoints": [
                {
                    "timeUnixNano": str(BASE_NS),
                    "scale": 2,
                    "zeroCount": "0",
                    "positive": {"offset": 0, "bucketCounts": ["1"]},
                    "negative": {"offset": 0, "bucketCounts": []},
                    "exemplars": [exemplar()],
                }
            ]
        },
    }
    item = parse_otlp_metrics(otlp_text([metric]), "metrics.json").exemplars[0]
    assert item.metric_kind == "exponential_histogram"
    assert item.bucket_le is None


def test_otlp_invalid_json_raises_input_error() -> None:
    with pytest.raises(InputError):
        parse_otlp_metrics("{not json", "bad.json")


def test_otlp_metrics_document_rejected_as_traces() -> None:
    with pytest.raises(InputError):
        parse_otlp_traces(otlp_text([hist_metric("x", [])]), "metrics.json")


def test_otlp_traces_indexes_spans_and_service() -> None:
    dataset = parse_otlp_traces(traces_text([span()]), "traces.json")
    assert TRACE_1 in dataset.spans_by_trace
    assert SPAN_1 in dataset.spans_by_trace[TRACE_1]
    assert dataset.spans_by_trace[TRACE_1][SPAN_1].service == "test"
    assert dataset.traces_scanned == 1


def test_promtext_escaped_labels_are_unescaped() -> None:
    line = (
        'http_requests_total{path="a\\"b\\\\c\\nd"} 1 1000 '
        '# {trace_id="'
        + TRACE_1
        + '",span_id="'
        + SPAN_1
        + '"} 0.5 900'
    )
    dataset = parse_prometheus_text(line, "x.prom")
    assert dict(dataset.exemplars[0].series_labels)["path"] == 'a"b\\c\nd'


def test_promtext_utf8_metric_name_with_bare_first_label_token() -> None:
    line = (
        '{"weird.metric",service="a"} 1 1767225600000 '
        '# {trace_id="'
        + TRACE_1
        + '",span_id="'
        + SPAN_1
        + '"} 0.5 1767225599000'
    )
    item = parse_prometheus_text(line, "x.prom").exemplars[0]
    assert item.metric_name == "weird.metric"
    assert dict(item.series_labels) == {"service": "a"}


def test_promtext_infinite_bucket_previous_bound() -> None:
    text = "\n".join(
        [
            "# TYPE latency histogram",
            f'latency_bucket{{service="a",le="0.1"}} 1 {BASE_MS}',
            f'latency_bucket{{service="a",le="1"}} 2 {BASE_MS}',
            f'latency_bucket{{service="a",le="+Inf"}} 3 {BASE_MS} '
            f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 2.5 {EX_MS}',
        ]
    )
    item = parse_prometheus_text(text, "x.prom").exemplars[0]
    assert item.bucket_le == float("inf")
    assert item.bucket_prev_le == 1.0


def test_promtext_counter_total_type_resolves_base_name() -> None:
    line = (
        "# TYPE foo counter\n"
        f'foo_total 1 {BASE_MS} # {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 {EX_MS}'
    )
    item = parse_prometheus_text(line, "x.prom").exemplars[0]
    assert item.metric_name == "foo"
    assert item.metric_kind == "counter"


def test_promtext_malformed_line_is_a_diagnostic_not_a_crash() -> None:
    dataset = parse_prometheus_text("this line is not valid prometheus at all", "x.prom")
    assert dataset.exemplars == []
    assert len(dataset.diagnostics) == 1


def test_otlp_attributes_render_deterministically() -> None:
    point = hist_point([exemplar()], labels={"a": "b"})
    point["attributes"] = attributes(a="b") + [
        {"key": "flag", "value": {"boolValue": True}},
        {"key": "n", "value": {"intValue": "7"}},
    ]
    item = parse_otlp_metrics(
        otlp_text([hist_metric("latency", [point])]), "metrics.json"
    ).exemplars[0]
    assert dict(item.series_labels)["flag"] == "true"
    assert dict(item.series_labels)["n"] == "7"


def test_openmetrics_float_seconds_timestamps_are_normalised() -> None:
    line = (
        "# TYPE c counter\n"
        'c_total 1 1767225600.5 '
        f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 1767225600.0'
    )
    item = parse_prometheus_text(line, "x.om").exemplars[0]
    assert item.sample_timestamp_ns == 1_767_225_600_500_000_000
    assert item.timestamp_ns == 1_767_225_600_000_000_000


def test_otlp_zero_timestamp_is_treated_as_unset() -> None:
    point = hist_point([], time_ns=0)
    point["exemplars"] = [
        {
            "timeUnixNano": "0",
            "asDouble": 0.05,
            "traceId": TRACE_1,
            "spanId": SPAN_1,
        }
    ]
    item = parse_otlp_metrics(otlp_text([hist_metric("latency", [point])]), "m.json").exemplars[0]
    assert item.timestamp_ns is None
    assert item.sample_timestamp_ns is None


def test_promtext_dunder_name_label_supplies_metric_name() -> None:
    line = (
        '{__name__="weird.metric",service="a"} 1 1767225600000 '
        f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 0.5 1767225599000'
    )
    item = parse_prometheus_text(line, "x.prom").exemplars[0]
    assert item.metric_name == "weird.metric"
    assert dict(item.series_labels) == {"service": "a"}


def test_promtext_quoted_type_name_with_spaces() -> None:
    line = (
        '# TYPE "my metric" counter\n'
        '{"my metric"} 1 1767225600000 '
        f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 1767225599000'
    )
    item = parse_prometheus_text(line, "x.prom").exemplars[0]
    assert item.metric_name == "my metric"
    assert item.metric_kind == "counter"


def test_otlp_non_increasing_bounds_are_a_diagnostic() -> None:
    point = hist_point([exemplar()], bounds=(1.0, 0.1), counts=(1, 1, 1))
    dataset = parse_otlp_metrics(otlp_text([hist_metric("latency", [point])]), "m.json")
    assert any("strictly increasing" in issue.message for issue in dataset.diagnostics)
    assert dataset.exemplars[0].bucket_le is None


def test_otlp_trace_list_rejected_as_metrics() -> None:
    document = [{"resourceSpans": [{"scopeSpans": [{"spans": [span()]}]}]}]
    with pytest.raises(InputError):
        parse_otlp_metrics(json.dumps(document), "traces.json")


def test_otlp_overflowing_integer_exemplar_value_is_invalid() -> None:
    point = hist_point([], time_ns=BASE_NS)
    point["exemplars"] = [
        {
            "timeUnixNano": str(EX_NS),
            "asInt": "1" + "0" * 400,
            "traceId": TRACE_1,
            "spanId": SPAN_1,
        }
    ]
    item = parse_otlp_metrics(otlp_text([hist_metric("latency", [point])]), "m.json").exemplars[0]
    assert item.value is None


def test_detect_format_trusts_json_suffix_for_null_document() -> None:
    from baysoz_exemplarproof.util import detect_format

    assert detect_format("null", "x.json") == "otlp"
    assert detect_format("null", "x.prom") == "promtext"
    assert detect_format("{", "x.unknown") == "otlp"


def test_promtext_bucket_layout_is_per_scrape() -> None:
    text = "\n".join(
        [
            "# TYPE latency histogram",
            f'latency_bucket{{service="a",le="0.1"}} 1 {BASE_MS}',
            f'latency_bucket{{service="a",le="1"}} 2 {BASE_MS} '
            f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 0.7 {EX_MS}',
            f'latency_bucket{{service="a",le="0.1"}} 3 {BASE_MS + 1000}',
            f'latency_bucket{{service="a",le="0.5"}} 4 {BASE_MS + 1000}',
            f'latency_bucket{{service="a",le="1"}} 5 {BASE_MS + 1000}',
        ]
    )
    item = parse_prometheus_text(text, "x.prom").exemplars[0]
    assert item.bucket_prev_le == 0.1
    assert item.bucket_le == 1.0
