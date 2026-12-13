"""Normalised data model shared by parsers and the rule engine.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .util import series_key


class Severity(str, Enum):
    """Report severity, ordered from most to least urgent."""

    ERROR = "error"
    WARNING = "warning"
    NOTE = "note"

    @property
    def rank(self) -> int:
        return {"error": 0, "warning": 1, "note": 2}[self.value]

    @classmethod
    def coerce(cls, value: str) -> Severity:
        try:
            return cls(value)
        except ValueError as exc:
            raise ValueError(f"unknown severity: {value}") from exc


@dataclass(slots=True)
class Location:
    """A source location for a finding."""

    uri: str
    line: int = 1
    column: int = 1


@dataclass(slots=True)
class Span:
    """A minimal distributed-trace span used for link verification."""

    trace_id: str
    span_id: str
    name: str = ""
    parent_span_id: str | None = None
    start_ns: int | None = None
    end_ns: int | None = None
    service: str = ""


@dataclass(slots=True)
class Exemplar:
    """A single exemplar observation, normalised across input dialects."""

    metric_name: str
    metric_kind: str
    series_labels: tuple[tuple[str, str], ...]
    labels: tuple[tuple[str, str], ...]
    value: float | None
    timestamp_ns: int | None
    trace_id: str | None
    span_id: str | None
    sample_timestamp_ns: int | None
    origin: str
    location: Location
    bucket_le: float | None = None
    bucket_prev_le: float | None = None
    bucket_monotonic: bool | None = None
    component: str | None = None

    @property
    def series_key(self) -> str:
        return series_key(self.metric_name, self.series_labels)

    @property
    def labels_dict(self) -> dict[str, str]:
        return dict(self.labels)

    @property
    def series_labels_dict(self) -> dict[str, str]:
        return dict(self.series_labels)

    @property
    def component_key(self) -> str:
        return self.component or self.metric_kind


@dataclass(slots=True)
class ParseIssue:
    """A non-fatal structural problem discovered while parsing."""

    severity: Severity
    message: str
    location: Location


@dataclass(slots=True)
class Dataset:
    """Everything extracted from one or more metric/trace inputs."""

    exemplars: list[Exemplar] = field(default_factory=list)
    metric_kinds: dict[str, str] = field(default_factory=dict)
    metric_label_names: dict[str, set[str]] = field(default_factory=dict)
    spans_by_trace: dict[str, dict[str, Span]] = field(default_factory=dict)
    diagnostics: list[ParseIssue] = field(default_factory=list)
    files_scanned: list[str] = field(default_factory=list)
    metrics_scanned: int = 0
    samples_scanned: int = 0
    traces_scanned: int = 0
    spans_scanned: int = 0
    trace_inputs: int = 0

    def merge(self, other: Dataset) -> None:
        """Merge another dataset into this one."""

        self.exemplars.extend(other.exemplars)
        self.metric_kinds.update(other.metric_kinds)
        for name, names in other.metric_label_names.items():
            self.metric_label_names.setdefault(name, set()).update(names)
        for trace_id, spans in other.spans_by_trace.items():
            self.spans_by_trace.setdefault(trace_id, {}).update(spans)
        self.diagnostics.extend(other.diagnostics)
        for uri in other.files_scanned:
            if uri not in self.files_scanned:
                self.files_scanned.append(uri)
        self.metrics_scanned += other.metrics_scanned
        self.samples_scanned += other.samples_scanned
        self.traces_scanned += other.traces_scanned
        self.spans_scanned += other.spans_scanned
        self.trace_inputs += other.trace_inputs

    def series_counts(self) -> dict[str, int]:
        """Count exemplars per series identity."""

        counts: dict[str, int] = {}
        for exemplar in self.exemplars:
            key = exemplar.series_key
            counts[key] = counts.get(key, 0) + 1
        return counts


@dataclass(slots=True)
class Finding:
    """A rule violation ready for text, JSON, or SARIF rendering."""

    rule_id: str
    severity: Severity
    message: str
    location: Location
    metric: str
    series: str
    properties: dict[str, Any]
    fingerprint: str


@dataclass(slots=True)
class Analysis:
    """The complete result of running the rule engine."""

    findings: list[Finding]
    dataset: Dataset
    fail_on: str
    ignored: list[str]
    policy: dict[str, Any] = field(default_factory=dict)

    def severity_counts(self) -> dict[str, int]:
        counts = {"error": 0, "warning": 0, "note": 0}
        for finding in self.findings:
            counts[finding.severity.value] += 1
        return counts

    def rule_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for finding in self.findings:
            counts[finding.rule_id] = counts.get(finding.rule_id, 0) + 1
        return dict(sorted(counts.items()))

    def failing(self) -> bool:
        if self.fail_on == "none":
            return False
        threshold = Severity.coerce(self.fail_on).rank
        return any(finding.severity.rank <= threshold for finding in self.findings)

    def status(self) -> str:
        return "fail" if self.failing() else "pass"
