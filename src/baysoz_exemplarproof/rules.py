"""Deterministic exemplar rule catalog and analysis engine.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .config import Config
from .model import (
    Analysis,
    Dataset,
    Exemplar,
    Finding,
    Location,
    Severity,
    Span,
)
from .util import fingerprint, format_number, is_valid_span_id, is_valid_trace_id

_EXEMPLAR_KINDS = frozenset({"counter", "sum", "histogram", "exponential_histogram"})
_INVALID_COMPONENTS = frozenset({"sum", "count", "created"})


@dataclass(frozen=True, slots=True)
class Rule:
    """Static metadata for one deterministic check."""

    id: str
    name: str
    severity: Severity
    short: str
    description: str
    tags: tuple[str, ...]


RULES: tuple[Rule, ...] = (
    Rule(
        "EXM001",
        "invalid-trace-id",
        Severity.ERROR,
        "Exemplar trace id is not canonical 32-char lowercase hex",
        "W3C Trace Context and OpenTelemetry require a 32-character lowercase hexadecimal "
        "trace id that is not all zeroes. Non-canonical ids break metric-to-trace lookup.",
        ("exemplar", "trace-context", "identity"),
    ),
    Rule(
        "EXM002",
        "invalid-span-id",
        Severity.ERROR,
        "Exemplar span id is not canonical 16-char lowercase hex",
        "A present span id must be 16 lowercase hexadecimal characters and must not be all "
        "zeroes, otherwise the exemplar cannot resolve to a span.",
        ("exemplar", "trace-context", "identity"),
    ),
    Rule(
        "EXM003",
        "missing-span-id",
        Severity.NOTE,
        "Exemplar does not carry a span id",
        "Span ids are optional in Prometheus classic exemplars but required for precise "
        "metric-to-span navigation. Enable require_span_id to make this an error.",
        ("exemplar", "trace-context", "completeness"),
    ),
    Rule(
        "EXM004",
        "exemplar-on-unsupported-type",
        Severity.ERROR,
        "Exemplars are attached to an unsupported metric type or component",
        "OpenTelemetry attaches exemplars to counters, sums, histograms and exponential "
        "histograms. Gauges, summaries, untyped series, and histogram _sum/_count/_created "
        "components must not carry exemplars.",
        ("exemplar", "semantics"),
    ),
    Rule(
        "EXM005",
        "future-exemplar",
        Severity.WARNING,
        "Exemplar timestamp is in the future relative to its sample",
        "An exemplar newer than its enclosing sample by more than the configured skew "
        "indicates clock skew or a timestamp-unit bug (seconds versus milliseconds).",
        ("exemplar", "time", "clock-skew"),
    ),
    Rule(
        "EXM006",
        "stale-exemplar",
        Severity.WARNING,
        "Exemplar timestamp is older than the configured age budget",
        "Exemplars older than the maximum age are likely to be rejected, deduplicated, or "
        "expired by the backend, silently breaking trace jumps.",
        ("exemplar", "time", "retention"),
    ),
    Rule(
        "EXM007",
        "duplicate-exemplar",
        Severity.WARNING,
        "Exact duplicate exemplar in the same series",
        "Duplicate (trace id, span id, value, timestamp) exemplars inflate reservoirs and "
        "usually indicate a replay or double-export bug.",
        ("exemplar", "deduplication"),
    ),
    Rule(
        "EXM008",
        "bucket-oversubscription",
        Severity.WARNING,
        "More exemplars than allowed for one classic histogram bucket",
        "Prometheus classic histograms retain one exemplar per bucket per scrape. Exceeding "
        "the configured cap means earlier exemplars are silently evicted.",
        ("exemplar", "histogram", "reservoir"),
    ),
    Rule(
        "EXM009",
        "exemplar-outside-bucket",
        Severity.ERROR,
        "Exemplar value does not fall inside its histogram bucket",
        "A classic histogram bucket with upper bound le covers (previous_le, le]. An exemplar "
        "value outside that interval is attributed to the wrong bucket and misleads latency "
        "drill-downs.",
        ("exemplar", "histogram", "correctness"),
    ),
    Rule(
        "EXM010",
        "exemplar-label-collision",
        Severity.WARNING,
        "Exemplar attribute name collides with a metric label name",
        "Filtered exemplar attributes must not shadow metric series labels, otherwise the "
        "rendered exemplar becomes ambiguous or overwrites series identity.",
        ("exemplar", "labels", "ambiguity"),
    ),
    Rule(
        "EXM011",
        "trace-id-in-series-labels",
        Severity.ERROR,
        "Trace or span id appears as a regular metric label",
        "Promoting trace_id or span_id into series identity explodes cardinality and destroys "
        "aggregation. These identifiers belong inside exemplars only.",
        ("exemplar", "cardinality", "labels"),
    ),
    Rule(
        "EXM012",
        "dangling-trace-link",
        Severity.WARNING,
        "Exemplar references a trace that is absent from the supplied trace data",
        "When trace data is supplied, every exemplar trace id must resolve to at least one "
        "span. Dangling links make metric-to-trace jumps fail in production.",
        ("exemplar", "correlation", "trace"),
    ),
    Rule(
        "EXM013",
        "dangling-span-link",
        Severity.WARNING,
        "Exemplar references a span that is absent from its trace",
        "The exemplar span id must exist inside the referenced trace; otherwise the UI cannot "
        "highlight the exact span.",
        ("exemplar", "correlation", "trace"),
    ),
    Rule(
        "EXM014",
        "trace-clock-skew",
        Severity.WARNING,
        "Exemplar timestamp lies outside its matched span window",
        "An exemplar should be temporally close to the span it references. A large gap signals "
        "clock skew, buffering delay, or a mis-attributed exemplar.",
        ("exemplar", "correlation", "clock-skew"),
    ),
    Rule(
        "EXM015",
        "invalid-exemplar-value",
        Severity.ERROR,
        "Exemplar value is missing, NaN, or infinite",
        "Exemplar values must be finite numbers. Missing, NaN, or infinite values cannot be "
        "plotted or compared against histogram bounds.",
        ("exemplar", "numeric"),
    ),
    Rule(
        "EXM016",
        "exemplar-reservoir-overflow",
        Severity.WARNING,
        "Series exceeds the configured exemplar reservoir budget",
        "Too many exemplars for one series indicates over-emission and can trigger backend "
        "sampling, rate limiting, or silent drops.",
        ("exemplar", "reservoir", "volume"),
    ),
    Rule(
        "EXM017",
        "nonmonotonic-bucket-counts",
        Severity.WARNING,
        "Histogram bucket counts are not monotonic",
        "Non-monotonic cumulative bucket counts make bucket-bound reasoning unreliable and "
        "usually indicate a broken exporter or partial scrape.",
        ("exemplar", "histogram", "integrity"),
    ),
    Rule(
        "EXM018",
        "missing-trace-id",
        Severity.ERROR,
        "Exemplar has no trace id",
        "An exemplar without a trace id cannot link a metric observation to a trace. "
        "Prometheus requires a trace_id exemplar label.",
        ("exemplar", "correlation", "trace"),
    ),
    Rule(
        "EXM019",
        "malformed-input",
        Severity.WARNING,
        "Input contains a structurally malformed fragment",
        "The parser skipped or recovered from a malformed fragment. Inspect the source to "
        "ensure the exporter or scrape payload is well formed.",
        ("input", "parser"),
    ),
    Rule(
        "EXM020",
        "exemplar-timestamp-order",
        Severity.WARNING,
        "Exemplar timestamps are out of order within a series",
        "Out-of-order exemplar timestamps can be rejected by Prometheus or cause the newest "
        "trace link to be lost.",
        ("exemplar", "time", "ordering"),
    ),
)

_BY_ID = {rule.id: rule for rule in RULES}


def rule_catalog() -> list[dict[str, Any]]:
    """Return the rule catalog as JSON-serialisable dictionaries."""

    return [
        {
            "id": rule.id,
            "name": rule.name,
            "default_severity": rule.severity.value,
            "short": rule.short,
            "description": rule.description,
            "tags": list(rule.tags),
        }
        for rule in RULES
    ]


class Analyzer:
    """Apply the deterministic rule catalog to a parsed Dataset."""

    def __init__(self, dataset: Dataset, config: Config) -> None:
        self.dataset = dataset
        self.config = config

    def run(self) -> Analysis:
        findings: list[Finding] = []
        for issue in self.dataset.diagnostics:
            findings.append(
                self._make("EXM019", issue.severity, issue.message, issue.location, "", "", {})
            )
        grouped: dict[str, list[Exemplar]] = {}
        for exemplar in self.dataset.exemplars:
            grouped.setdefault(exemplar.series_key, []).append(exemplar)
        for exemplar in self.dataset.exemplars:
            self._check_exemplar(exemplar, findings)
        for series, items in grouped.items():
            self._check_series(series, items, findings)
        ignored = list(self.config.ignore)
        kept = [finding for finding in findings if finding.rule_id not in ignored]
        deduplicated: dict[str, Finding] = {}
        for finding in kept:
            deduplicated.setdefault(finding.fingerprint, finding)
        ordered = sorted(
            deduplicated.values(),
            key=lambda item: (
                item.severity.rank,
                item.location.uri,
                item.location.line,
                item.location.column,
                item.rule_id,
                item.message,
            ),
        )
        return Analysis(
            findings=ordered,
            dataset=self.dataset,
            fail_on=self.config.fail_on,
            ignored=ignored,
            policy=self.config.to_dict(),
        )

    def _make(
        self,
        rule_id: str,
        severity: Severity,
        message: str,
        location: Location,
        metric: str,
        series: str,
        properties: dict[str, Any],
    ) -> Finding:
        detail = ";".join(f"{key}={properties[key]!r}" for key in sorted(properties))
        digest = fingerprint(
            rule_id, location.uri, location.line, metric, series, message, detail
        )
        return Finding(
            rule_id=rule_id,
            severity=severity,
            message=message,
            location=location,
            metric=metric,
            series=series,
            properties=properties,
            fingerprint=digest[:32],
        )

    def _check_exemplar(self, exemplar: Exemplar, findings: list[Finding]) -> None:
        trace_id = exemplar.trace_id
        span_id = exemplar.span_id
        props = {"trace_id": trace_id, "span_id": span_id}
        if not trace_id:
            findings.append(
                self._make(
                    "EXM018",
                    Severity.ERROR,
                    "exemplar has no trace_id",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )
        elif not is_valid_trace_id(trace_id):
            findings.append(
                self._make(
                    "EXM001",
                    Severity.ERROR,
                    f"trace_id {trace_id!r} is not 32 lowercase hex characters or is all zeroes",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )
        if not span_id:
            severity = Severity.ERROR if self.config.require_span_id else Severity.NOTE
            findings.append(
                self._make(
                    "EXM003",
                    severity,
                    "exemplar does not carry a span_id",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )
        elif not is_valid_span_id(span_id):
            findings.append(
                self._make(
                    "EXM002",
                    Severity.ERROR,
                    f"span_id {span_id!r} is not 16 lowercase hex characters or is all zeroes",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )
        if exemplar.metric_kind not in _EXEMPLAR_KINDS or (
            exemplar.component in _INVALID_COMPONENTS
        ):
            component = exemplar.component or exemplar.metric_kind
            findings.append(
                self._make(
                    "EXM004",
                    Severity.ERROR,
                    f"exemplars are not valid on {exemplar.metric_kind} component {component!r}",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )
        if exemplar.value is None or not math.isfinite(exemplar.value):
            findings.append(
                self._make(
                    "EXM015",
                    Severity.ERROR,
                    f"exemplar value is {format_number(exemplar.value)}",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )
        self._check_time(exemplar, findings, props)
        self._check_bucket(exemplar, findings, props)
        self._check_labels(exemplar, findings, props)
        self._check_trace_link(exemplar, findings, props)

    def _check_time(
        self, exemplar: Exemplar, findings: list[Finding], props: dict[str, Any]
    ) -> None:
        if exemplar.timestamp_ns is None or exemplar.sample_timestamp_ns is None:
            return
        future_ns = int(self.config.future_skew_s * 1_000_000_000)
        age_ns = int(self.config.max_exemplar_age_s * 1_000_000_000)
        delta = exemplar.sample_timestamp_ns - exemplar.timestamp_ns
        if delta < -future_ns:
            findings.append(
                self._make(
                    "EXM005",
                    Severity.WARNING,
                    f"exemplar is {-delta / 1e9:.3f}s newer than its sample "
                    f"(allowed skew {self.config.future_skew_s:g}s)",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )
        elif delta > age_ns:
            findings.append(
                self._make(
                    "EXM006",
                    Severity.WARNING,
                    f"exemplar is {delta / 1e9:.3f}s older than its sample "
                    f"(max age {self.config.max_exemplar_age_s:g}s)",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )

    def _check_bucket(
        self, exemplar: Exemplar, findings: list[Finding], props: dict[str, Any]
    ) -> None:
        if not self.config.check_bucket_bounds or exemplar.bucket_le is None:
            return
        if exemplar.value is None or not math.isfinite(exemplar.value):
            return
        if exemplar.bucket_monotonic is False:
            return
        previous = exemplar.bucket_prev_le
        lower = -math.inf if previous is None else previous
        tolerance = self.config.bucket_tolerance
        if exemplar.value <= lower - tolerance or exemplar.value > exemplar.bucket_le + tolerance:
            findings.append(
                self._make(
                    "EXM009",
                    Severity.ERROR,
                    f"value {format_number(exemplar.value)} is outside bucket "
                    f"({format_number(previous)}, {format_number(exemplar.bucket_le)}]",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )

    def _check_labels(
        self, exemplar: Exemplar, findings: list[Finding], props: dict[str, Any]
    ) -> None:
        metric_labels = set(exemplar.series_labels_dict)
        collisions = sorted((set(exemplar.labels_dict) & metric_labels) - {"trace_id", "span_id"})
        if collisions:
            findings.append(
                self._make(
                    "EXM010",
                    Severity.WARNING,
                    f"exemplar attribute(s) shadow metric label(s): {', '.join(collisions)}",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )

    def _check_trace_link(
        self, exemplar: Exemplar, findings: list[Finding], props: dict[str, Any]
    ) -> None:
        if not self.config.check_trace_links or self.dataset.trace_inputs == 0:
            return
        if not is_valid_trace_id(exemplar.trace_id):
            return
        trace_id = exemplar.trace_id or ""
        spans = self.dataset.spans_by_trace.get(trace_id)
        if spans is None:
            findings.append(
                self._make(
                    "EXM012",
                    Severity.WARNING,
                    f"trace {trace_id} is not present in the supplied trace data",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )
            return
        if not is_valid_span_id(exemplar.span_id):
            return
        span_id = exemplar.span_id or ""
        span = spans.get(span_id)
        if span is None:
            findings.append(
                self._make(
                    "EXM013",
                    Severity.WARNING,
                    f"span {span_id} is not present inside trace {trace_id}",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )
            return
        self._check_span_clock(exemplar, span, findings, props)

    def _check_span_clock(
        self,
        exemplar: Exemplar,
        span: Span,
        findings: list[Finding],
        props: dict[str, Any],
    ) -> None:
        if exemplar.timestamp_ns is None or span.start_ns is None:
            return
        end = span.end_ns if span.end_ns is not None and span.end_ns >= span.start_ns else (
            span.start_ns
        )
        skew = int(self.config.trace_clock_skew_s * 1_000_000_000)
        if exemplar.timestamp_ns < span.start_ns - skew or exemplar.timestamp_ns > end + skew:
            findings.append(
                self._make(
                    "EXM014",
                    Severity.WARNING,
                    f"exemplar timestamp is outside matched span window by more than "
                    f"{self.config.trace_clock_skew_s:g}s",
                    exemplar.location,
                    exemplar.metric_name,
                    exemplar.series_key,
                    props,
                )
            )

    def _check_series(
        self, series: str, items: list[Exemplar], findings: list[Finding]
    ) -> None:
        first = items[0]
        leaked = sorted({"trace_id", "span_id"} & set(first.series_labels_dict))
        if leaked:
            findings.append(
                self._make(
                    "EXM011",
                    Severity.ERROR,
                    f"series labels contain high-cardinality identifier(s): {', '.join(leaked)}",
                    first.location,
                    first.metric_name,
                    series,
                    {},
                )
            )
        if len(items) > self.config.max_exemplars_per_series:
            findings.append(
                self._make(
                    "EXM016",
                    Severity.WARNING,
                    f"series has {len(items)} exemplars, above the configured cap of "
                    f"{self.config.max_exemplars_per_series}",
                    first.location,
                    first.metric_name,
                    series,
                    {},
                )
            )
        nonmonotonic = next(
            (item for item in items if item.bucket_monotonic is False),
            None,
        )
        if nonmonotonic is not None:
            findings.append(
                self._make(
                    "EXM017",
                    Severity.WARNING,
                    "cumulative histogram bucket counts are not monotonic",
                    nonmonotonic.location,
                    nonmonotonic.metric_name,
                    series,
                    {},
                )
            )
        self._check_duplicates(series, items, findings)
        self._check_bucket_cap(series, items, findings)
        self._check_order(series, items, findings)

    def _check_duplicates(
        self, series: str, items: list[Exemplar], findings: list[Finding]
    ) -> None:
        seen: set[tuple[str, str, str, int | None]] = set()
        for item in items:
            value = "none" if item.value is None else format(item.value, ".17g")
            key = (item.trace_id or "", item.span_id or "", value, item.timestamp_ns)
            if key in seen:
                findings.append(
                    self._make(
                        "EXM007",
                        Severity.WARNING,
                        "duplicate (trace_id, span_id, value, timestamp) exemplar",
                        item.location,
                        item.metric_name,
                        series,
                        {"trace_id": item.trace_id, "span_id": item.span_id},
                    )
                )
            else:
                seen.add(key)

    def _check_bucket_cap(
        self, series: str, items: list[Exemplar], findings: list[Finding]
    ) -> None:
        cap = self.config.max_exemplars_per_bucket
        counts: dict[tuple[float, int | None], list[Exemplar]] = {}
        for item in items:
            if item.origin != "promtext" or item.bucket_le is None:
                continue
            key = (item.bucket_le, item.sample_timestamp_ns)
            counts.setdefault(key, []).append(item)
        for (le, _), bucket_items in counts.items():
            if len(bucket_items) > cap:
                findings.append(
                    self._make(
                        "EXM008",
                        Severity.WARNING,
                        f"bucket {format_number(le)} has {len(bucket_items)} exemplars "
                        f"(cap {cap})",
                        bucket_items[cap].location,
                        bucket_items[0].metric_name,
                        series,
                        {},
                    )
                )

    def _check_order(self, series: str, items: list[Exemplar], findings: list[Finding]) -> None:
        last: dict[float | None, int] = {}
        for item in items:
            if item.timestamp_ns is None or item.origin != "promtext":
                continue
            group: float | None = item.bucket_le
            previous = last.get(group)
            if previous is not None and item.timestamp_ns < previous:
                findings.append(
                    self._make(
                        "EXM020",
                        Severity.WARNING,
                        "exemplar timestamp is older than a preceding exemplar in the series",
                        item.location,
                        item.metric_name,
                        series,
                        {"trace_id": item.trace_id, "span_id": item.span_id},
                    )
                )
            last[group] = max(previous or 0, item.timestamp_ns)


def analyze(dataset: Dataset, config: Config) -> Analysis:
    """Convenience wrapper that runs the analyzer once."""

    return Analyzer(dataset, config).run()
