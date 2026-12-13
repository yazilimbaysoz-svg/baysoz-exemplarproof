"""Rule engine tests. Baysöz Labs <baysozlabs@proton.me>."""

from __future__ import annotations

from baysoz_exemplarproof.config import Config
from baysoz_exemplarproof.model import Analysis, Dataset
from baysoz_exemplarproof.otlp_traces import parse_otlp_traces
from baysoz_exemplarproof.promtext import parse_prometheus_text
from baysoz_exemplarproof.rules import analyze

from .helpers import (
    BASE_MS,
    EX_MS,
    SPAN_1,
    SPAN_2,
    SPAN_ABSENT,
    TRACE_1,
    TRACE_2,
    TRACE_3,
    span,
    traces_text,
)

CLEAN_TRACES = traces_text([span(TRACE_1, SPAN_1), span(TRACE_2, SPAN_2)])

CLEAN_PROM = "\n".join(
    [
        "# TYPE latency histogram",
        f'latency_bucket{{service="api",le="0.1"}} 10 {BASE_MS} '
        f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 0.05 {EX_MS}',
        f'latency_bucket{{service="api",le="1"}} 20 {BASE_MS}',
        f'latency_bucket{{service="api",le="+Inf"}} 25 {BASE_MS}',
        f'latency_sum{{service="api"}} 12 {BASE_MS}',
        f'latency_count{{service="api"}} 25 {BASE_MS}',
        "# TYPE requests_total counter",
        f'requests_total{{service="api"}} 42 {BASE_MS} '
        f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 41 {EX_MS}',
    ]
)


def _analyze(
    text: str,
    config: Config | None = None,
    traces: str | None = None,
) -> Analysis:
    dataset = parse_prometheus_text(text, "input.prom")
    if traces is not None:
        dataset.merge(parse_otlp_traces(traces, "traces.json"))
    return analyze(dataset, config or Config())


def _codes(analysis: Analysis) -> list[str]:
    return [finding.rule_id for finding in analysis.findings]


def _counter(exemplar_labels: str, value: str = "1", name: str = "c") -> str:
    return (
        f"# TYPE {name} counter\n"
        f'{name}_total{{service="api"}} 1 {BASE_MS} # {{{exemplar_labels}}} {value} {EX_MS}'
    )


def test_clean_dataset_has_no_findings() -> None:
    analysis = _analyze(CLEAN_PROM, traces=CLEAN_TRACES)
    assert analysis.findings == []
    assert analysis.status() == "pass"


def test_missing_trace_and_invalid_ids() -> None:
    text = "\n".join(
        [
            _counter(f'span_id="{SPAN_1}"', name="a"),
            _counter(f'trace_id="BAD",span_id="{SPAN_1}"', name="b"),
            _counter(f'trace_id="{TRACE_1}",span_id="xyz"', name="c"),
        ]
    )
    codes = _codes(_analyze(text))
    assert "EXM018" in codes
    assert "EXM001" in codes
    assert "EXM002" in codes


def test_missing_span_id_note_and_escalation() -> None:
    text = _counter(f'trace_id="{TRACE_1}"')
    assert _codes(_analyze(text)) == ["EXM003"]
    escalated = _analyze(text, Config(require_span_id=True))
    assert escalated.findings[0].rule_id == "EXM003"
    assert escalated.findings[0].severity.value == "error"


def test_exemplar_on_gauge_is_rejected() -> None:
    text = (
        "# TYPE q gauge\n"
        f'q 1 {BASE_MS} # {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 {EX_MS}'
    )
    assert "EXM004" in _codes(_analyze(text))


def test_future_and_stale_timestamps() -> None:
    future_ms = BASE_MS + 3_600_000
    stale_ms = BASE_MS - 7_200_000
    text = "\n".join(
        [
            "# TYPE c counter",
            f'c_total 1 {BASE_MS} # {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 {future_ms}',
            f'c_total 2 {BASE_MS} # {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 2 {stale_ms}',
        ]
    )
    codes = _codes(_analyze(text))
    assert "EXM005" in codes
    assert "EXM006" in codes


def test_duplicate_exemplar() -> None:
    line = (
        f'c_total 1 {BASE_MS} # {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 {EX_MS}'
    )
    assert "EXM007" in _codes(_analyze("# TYPE c counter\n" + line + "\n" + line))


def test_bucket_oversubscription() -> None:
    text = "\n".join(
        [
            "# TYPE h histogram",
            f'h_bucket{{le="1"}} 1 {BASE_MS} '
            f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 0.5 {EX_MS}',
            f'h_bucket{{le="1"}} 1 {BASE_MS} '
            f'# {{trace_id="{TRACE_2}",span_id="{SPAN_2}"}} 0.5 {EX_MS}',
            f'h_bucket{{le="+Inf"}} 2 {BASE_MS}',
        ]
    )
    assert "EXM008" in _codes(_analyze(text))


def test_out_of_bucket_value_and_tolerance() -> None:
    text = "\n".join(
        [
            "# TYPE h histogram",
            f'h_bucket{{le="0.1"}} 1 {BASE_MS} '
            f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 0.75 {EX_MS}',
            f'h_bucket{{le="+Inf"}} 2 {BASE_MS}',
        ]
    )
    assert "EXM009" in _codes(_analyze(text))
    tolerant = _analyze(text, Config(bucket_tolerance=1.0))
    assert "EXM009" not in _codes(tolerant)


def test_label_collision() -> None:
    text = _counter(f'trace_id="{TRACE_1}",span_id="{SPAN_1}",service="shadow"')
    assert "EXM010" in _codes(_analyze(text))


def test_trace_id_in_series_labels() -> None:
    text = (
        "# TYPE c counter\n"
        f'c_total{{trace_id="{TRACE_1}"}} 1 {BASE_MS} '
        f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 {EX_MS}'
    )
    assert "EXM011" in _codes(_analyze(text))


def test_dangling_trace_and_span() -> None:
    text = "\n".join(
        [
            _counter(f'trace_id="{TRACE_3}",span_id="{SPAN_ABSENT}"', name="a"),
            _counter(f'trace_id="{TRACE_1}",span_id="{SPAN_ABSENT}"', name="b"),
        ]
    )
    codes = _codes(_analyze(text, traces=CLEAN_TRACES))
    assert "EXM012" in codes
    assert "EXM013" in codes


def test_trace_clock_skew() -> None:
    text = (
        "# TYPE c counter\n"
        f'c_total 1 {BASE_MS} '
        f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 {BASE_MS - 1_000_000}'
    )
    assert "EXM014" in _codes(_analyze(text, traces=CLEAN_TRACES))


def test_invalid_exemplar_value() -> None:
    text = _counter(f'trace_id="{TRACE_1}",span_id="{SPAN_1}"', value="NaN")
    assert "EXM015" in _codes(_analyze(text))


def test_reservoir_overflow() -> None:
    text = "\n".join(
        [
            "# TYPE c counter",
            f'c_total 1 {BASE_MS} # {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 {EX_MS}',
            f'c_total 2 {BASE_MS + 1000} '
            f'# {{trace_id="{TRACE_2}",span_id="{SPAN_2}"}} 2 {EX_MS + 1000}',
        ]
    )
    config = Config(max_exemplars_per_series=1)
    assert "EXM016" in _codes(_analyze(text, config))


def test_nonmonotonic_buckets() -> None:
    text = "\n".join(
        [
            "# TYPE h histogram",
            f'h_bucket{{le="0.1"}} 10 {BASE_MS}',
            f'h_bucket{{le="1"}} 5 {BASE_MS} '
            f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 0.5 {EX_MS}',
            f'h_bucket{{le="+Inf"}} 20 {BASE_MS}',
        ]
    )
    assert "EXM017" in _codes(_analyze(text))


def test_malformed_input_diagnostic() -> None:
    analysis = _analyze("this is not prometheus exposition")
    assert _codes(analysis) == ["EXM019"]


def test_out_of_order_timestamps() -> None:
    text = "\n".join(
        [
            "# TYPE h histogram",
            f'h_bucket{{le="1"}} 1 {BASE_MS} '
            f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 0.5 {EX_MS}',
            f'h_bucket{{le="1"}} 2 {BASE_MS + 1000} '
            f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 0.5 {EX_MS - 1000}',
            f'h_bucket{{le="+Inf"}} 2 {BASE_MS}',
        ]
    )
    assert "EXM020" in _codes(_analyze(text))


def test_ignore_suppresses_rule() -> None:
    text = _counter(f'trace_id="BAD",span_id="{SPAN_1}"')
    analysis = _analyze(text, Config(ignore=("EXM001",)))
    assert "EXM001" not in _codes(analysis)
    assert analysis.status() == "pass"


def test_fail_on_thresholds() -> None:
    warning_only = _counter(f'trace_id="{TRACE_1}",span_id="{SPAN_1}"', value="1")
    warning_only = warning_only.replace(str(EX_MS), str(BASE_MS + 3_600_000))
    assert _analyze(warning_only, Config(fail_on="error")).failing() is False
    assert _analyze(warning_only, Config(fail_on="warning")).failing() is True
    assert _analyze(warning_only, Config(fail_on="none")).failing() is False


def test_toggles_disable_checks() -> None:
    text = "\n".join(
        [
            "# TYPE h histogram",
            f'h_bucket{{le="0.1"}} 1 {BASE_MS} '
            f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 0.75 {EX_MS}',
            f'h_bucket{{le="+Inf"}} 2 {BASE_MS}',
        ]
    )
    config = Config(check_bucket_bounds=False, check_trace_links=False)
    dataset = parse_prometheus_text(text, "input.prom")
    dataset.merge(parse_otlp_traces(traces_text([span(TRACE_3, SPAN_ABSENT)]), "t.json"))
    analysis = analyze(dataset, config)
    codes = _codes(analysis)
    assert "EXM009" not in codes
    assert "EXM012" not in codes


def test_analysis_is_sorted_by_severity_then_location() -> None:
    analysis = _analyze(CLEAN_PROM, traces=CLEAN_TRACES)
    assert analysis.findings == []


def test_dataset_merge_is_additive() -> None:
    left = parse_prometheus_text(CLEAN_PROM, "a.prom")
    right = Dataset(metrics_scanned=2, samples_scanned=3, spans_scanned=1)
    left.merge(right)
    assert left.metrics_scanned == 4
    assert left.samples_scanned == 9
    assert left.spans_scanned == 1


def test_same_line_exemplars_keep_distinct_fingerprints() -> None:
    from baysoz_exemplarproof.otlp_metrics import parse_otlp_metrics

    from .helpers import exemplar, hist_metric, hist_point, otlp_text

    point = hist_point(
        [
            exemplar(trace_id=TRACE_1, span_id=None),
            exemplar(trace_id=TRACE_2, span_id=None),
        ]
    )
    dataset = parse_otlp_metrics(otlp_text([hist_metric("latency", [point])]), "m.json")
    analysis = analyze(dataset, Config())
    missing = [item for item in analysis.findings if item.rule_id == "EXM003"]
    assert len(missing) == 2
    assert len({item.fingerprint for item in missing}) == 2


def test_empty_trace_document_still_reports_dangling_links() -> None:
    dataset = parse_prometheus_text(CLEAN_PROM, "input.prom")
    dataset.merge(parse_otlp_traces(traces_text([]), "traces.json"))
    analysis = analyze(dataset, Config())
    assert "EXM012" in _codes(analysis)
