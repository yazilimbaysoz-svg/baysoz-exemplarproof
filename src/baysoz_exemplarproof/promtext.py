"""Prometheus/OpenMetrics text-exposition exemplar parser.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .model import Dataset, Exemplar, Location, ParseIssue, Severity
from .util import series_key, text_timestamp_to_ns

_LABEL_RE = re.compile(
    r'^(?P<key>[A-Za-z_][A-Za-z0-9_]*|"(?:\\.|[^"\\])*")\s*=\s*'
    r'"(?P<val>(?:\\.|[^"\\])*)"$'
)
_TYPE_RE = re.compile(
    r'^TYPE\s+(?P<name>"(?:\\.|[^"\\])*"|\S+)\s+(?P<kind>\S+)\s*$',
    re.IGNORECASE,
)
_HISTOGRAM_SUFFIXES = (
    ("_bucket", "bucket"),
    ("_sum", "sum"),
    ("_count", "count"),
    ("_created", "created"),
)


class _LineError(ValueError):
    """Raised internally when a line is syntactically invalid."""


@dataclass(slots=True)
class _Sample:
    name: str
    labels: tuple[tuple[str, str], ...]
    value: float
    timestamp_ns: int | None
    exemplar: _RawExemplar | None


@dataclass(slots=True)
class _RawExemplar:
    labels: tuple[tuple[str, str], ...]
    value: float
    timestamp_ns: int | None


@dataclass(slots=True)
class _RawRecord:
    base_name: str
    kind: str
    component: str
    series_labels: tuple[tuple[str, str], ...]
    exemplar: _RawExemplar
    sample_timestamp_ns: int | None
    bucket_le: float | None
    line: int


@dataclass(slots=True)
class _Bucket:
    le: float
    value: float
    timestamp_ns: int | None


def parse_prometheus_text(text: str, uri: str) -> Dataset:
    """Parse a Prometheus/OpenMetrics exposition payload into a Dataset."""

    dataset = Dataset(files_scanned=[uri])
    types: dict[str, str] = {}
    records: list[_RawRecord] = []
    buckets: dict[str, list[_Bucket]] = {}
    metric_names: set[str] = set()
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.rstrip("\r")
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            _parse_meta(stripped, types)
            continue
        try:
            sample = _parse_sample(stripped)
        except _LineError as exc:
            dataset.diagnostics.append(
                ParseIssue(Severity.WARNING, f"malformed sample: {exc}", Location(uri, lineno))
            )
            continue
        dataset.samples_scanned += 1
        base_name, kind, component = _classify(sample.name, types)
        dataset.metric_kinds.setdefault(base_name, kind)
        if base_name not in metric_names:
            metric_names.add(base_name)
            dataset.metrics_scanned += 1
        labels = sample.labels
        bucket_le: float | None = None
        if component == "bucket":
            bucket_le = _label_float(labels, "le")
            labels = tuple((key, value) for key, value in labels if key != "le")
            if bucket_le is None:
                dataset.diagnostics.append(
                    ParseIssue(
                        Severity.WARNING,
                        f"histogram bucket for {base_name} is missing a numeric le label",
                        Location(uri, lineno),
                    )
                )
            else:
                key = series_key(base_name, labels)
                buckets.setdefault(key, []).append(
                    _Bucket(bucket_le, sample.value, sample.timestamp_ns)
                )
        dataset.metric_label_names.setdefault(base_name, set()).update(
            key for key, _ in labels
        )
        if sample.exemplar is not None:
            records.append(
                _RawRecord(
                    base_name=base_name,
                    kind=kind,
                    component=component,
                    series_labels=labels,
                    exemplar=sample.exemplar,
                    sample_timestamp_ns=sample.timestamp_ns,
                    bucket_le=bucket_le,
                    line=lineno,
                )
            )
    layouts = _bucket_layouts(buckets)
    for record in records:
        dataset.exemplars.append(_to_exemplar(record, layouts, uri))
    return dataset


def _parse_meta(line: str, types: dict[str, str]) -> None:
    body = line[1:].strip()
    match = _TYPE_RE.match(body)
    if match is None:
        return
    name = _unquote(match.group("name"))
    kind = match.group("kind").strip().lower()
    if name and kind:
        types[name] = kind


def _classify(name: str, types: dict[str, str]) -> tuple[str, str, str]:
    exact = types.get(name)
    if exact is not None:
        return (name, exact, "sample")
    for suffix, component in _HISTOGRAM_SUFFIXES:
        if name.endswith(suffix):
            base = name[: -len(suffix)]
            default = "untyped" if component == "created" else "histogram"
            return (base, types.get(base, default), component)
    if name.endswith("_total"):
        base = name[:-6]
        if base in types:
            return (base, types[base], "sample")
        return (name, "counter", "sample")
    return (name, "untyped", "sample")


def _label_float(labels: tuple[tuple[str, str], ...], key: str) -> float | None:
    for name, value in labels:
        if name != key:
            continue
        if value in {"+Inf", "Inf", "inf", "+inf"}:
            return math.inf
        if value in {"-Inf", "-inf"}:
            return -math.inf
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _bucket_layouts(
    buckets: dict[str, list[_Bucket]],
) -> dict[str, dict[int | None, tuple[list[float], bool]]]:
    """Return per-scrape bucket layouts for each series.

    Scrapes can change their bucket set over time, so bounds and monotonicity are
    computed per sample timestamp rather than as a union across the whole file.
    """

    layouts: dict[str, dict[int | None, tuple[list[float], bool]]] = {}
    for key, entries in buckets.items():
        groups: dict[int | None, list[_Bucket]] = {}
        for entry in entries:
            groups.setdefault(entry.timestamp_ns, []).append(entry)
        per_scrape: dict[int | None, tuple[list[float], bool]] = {}
        for timestamp, group in groups.items():
            les = sorted({entry.le for entry in group})
            monotonic = True
            previous: float | None = None
            for entry in sorted(group, key=lambda item: item.le):
                if math.isnan(entry.value):
                    monotonic = False
                    break
                if previous is not None and entry.value < previous:
                    monotonic = False
                    break
                previous = entry.value
            per_scrape[timestamp] = (les, monotonic)
        layouts[key] = per_scrape
    return layouts


def _previous_bound(les: list[float], le: float) -> float:
    try:
        index = les.index(le)
    except ValueError:
        return -math.inf
    return les[index - 1] if index > 0 else -math.inf


def _to_exemplar(
    record: _RawRecord,
    layouts: dict[str, dict[int | None, tuple[list[float], bool]]],
    uri: str,
) -> Exemplar:
    labels = record.exemplar.labels
    label_map = dict(labels)
    key = series_key(record.base_name, record.series_labels)
    previous: float | None = None
    monotonic: bool | None = None
    layout = layouts.get(key, {}).get(record.sample_timestamp_ns)
    if record.bucket_le is not None and layout is not None:
        les, mono = layout
        previous = _previous_bound(les, record.bucket_le)
        monotonic = mono
    return Exemplar(
        metric_name=record.base_name,
        metric_kind=record.kind,
        series_labels=record.series_labels,
        labels=labels,
        value=record.exemplar.value,
        timestamp_ns=record.exemplar.timestamp_ns,
        trace_id=label_map.get("trace_id") or None,
        span_id=label_map.get("span_id") or None,
        sample_timestamp_ns=record.sample_timestamp_ns,
        origin="promtext",
        location=Location(uri, record.line, 1),
        bucket_le=record.bucket_le,
        bucket_prev_le=previous,
        bucket_monotonic=monotonic,
        component=record.component,
    )


def _parse_sample(line: str) -> _Sample:
    sample_part, exemplar_part = _split_exemplar(line)
    split = _split_selector(sample_part)
    if split is None:
        raise _LineError("expected '<metric>{...} <value> [timestamp]'")
    selector, value_text, timestamp_text = split
    name, labels = _parse_selector(selector)
    value = _parse_float(value_text, "sample value")
    timestamp = _parse_timestamp(timestamp_text)
    exemplar = _parse_exemplar(exemplar_part) if exemplar_part is not None else None
    return _Sample(name, labels, value, timestamp, exemplar)


def _split_exemplar(line: str) -> tuple[str, str | None]:
    in_quotes = False
    escaped = False
    depth = 0
    for index, char in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_quotes and char == "\\":
            escaped = True
            continue
        if char == '"':
            in_quotes = not in_quotes
            continue
        if in_quotes:
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth = max(0, depth - 1)
        elif char == "#" and depth == 0:
            rest = line[index + 1 :].lstrip()
            if rest.startswith("{"):
                return line[:index].rstrip(), rest
    return line.strip(), None


def _split_selector(text: str) -> tuple[str, str, str | None] | None:
    in_quotes = False
    escaped = False
    depth = 0
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if in_quotes and char == "\\":
            escaped = True
            continue
        if char == '"':
            in_quotes = not in_quotes
            continue
        if in_quotes:
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth = max(0, depth - 1)
        elif char.isspace() and depth == 0:
            selector = text[:index].strip()
            rest = text[index:].split()
            if not selector or not rest or len(rest) > 2:
                return None
            return selector, rest[0], rest[1] if len(rest) == 2 else None
    return None


def _parse_selector(selector: str) -> tuple[str, tuple[tuple[str, str], ...]]:
    text = selector.strip()
    labels: list[tuple[str, str]] = []
    if text.startswith("{"):
        if not text.endswith("}"):
            raise _LineError("unbalanced braces in metric selector")
        parts = _split_top_level(text[1:-1])
        if not parts:
            raise _LineError("empty metric selector")
        first = parts[0]
        if first.startswith('"') and "=" not in first:
            name = _unquote(first)
            parts = parts[1:]
        else:
            name = ""
        for part in parts:
            labels.append(_parse_label_pair(part))
    else:
        brace = text.find("{")
        if brace < 0:
            name = _unquote(text)
        else:
            name = _unquote(text[:brace].strip())
            if not text.endswith("}"):
                raise _LineError("unbalanced braces in metric selector")
            for part in _split_top_level(text[brace + 1 : -1]):
                labels.append(_parse_label_pair(part))
    for key, value in labels:
        if key == "__name__":
            if not name:
                name = value
            break
    labels = [(key, value) for key, value in labels if key != "__name__"]
    if not name:
        raise _LineError("metric name is empty")
    return name, tuple(sorted(labels))


def _parse_exemplar(text: str) -> _RawExemplar:
    if not text.startswith("{"):
        raise _LineError("exemplar must start with '{'")
    end = _matching_brace(text)
    if end < 0:
        raise _LineError("unbalanced braces in exemplar")
    labels: list[tuple[str, str]] = []
    for part in _split_top_level(text[1:end]):
        labels.append(_parse_label_pair(part))
    rest = text[end + 1 :].split()
    if not rest or len(rest) > 2:
        raise _LineError("exemplar must be '{labels} value [timestamp]'")
    value = _parse_float(rest[0], "exemplar value")
    timestamp = _parse_timestamp(rest[1] if len(rest) == 2 else None)
    return _RawExemplar(tuple(sorted(labels)), value, timestamp)


def _matching_brace(text: str) -> int:
    in_quotes = False
    escaped = False
    depth = 0
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if in_quotes and char == "\\":
            escaped = True
            continue
        if char == '"':
            in_quotes = not in_quotes
            continue
        if in_quotes:
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _parse_label_pair(part: str) -> tuple[str, str]:
    match = _LABEL_RE.match(part.strip())
    if match is None:
        raise _LineError(f"invalid label pair: {part.strip()!r}")
    key = _unquote(match.group("key"))
    return (key, _unescape(match.group("val")))


def _split_top_level(inner: str) -> list[str]:
    parts: list[str] = []
    start = 0
    in_quotes = False
    escaped = False
    for index, char in enumerate(inner):
        if escaped:
            escaped = False
            continue
        if in_quotes and char == "\\":
            escaped = True
            continue
        if char == '"':
            in_quotes = not in_quotes
            continue
        if in_quotes:
            continue
        if char == ",":
            part = inner[start:index].strip()
            if part:
                parts.append(part)
            start = index + 1
    tail = inner[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _unquote(text: str) -> str:
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        return _unescape(text[1:-1])
    return text


def _unescape(value: str) -> str:
    result: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            following = value[index + 1]
            mapping = {"n": "\n", "\\": "\\", '"': '"', "t": "\t"}
            result.append(mapping.get(following, "\\" + following))
            index += 2
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _parse_float(text: str, label: str) -> float:
    try:
        return float(text)
    except ValueError as exc:
        raise _LineError(f"invalid {label}: {text!r}") from exc


def _parse_timestamp(text: str | None) -> int | None:
    if text is None or text == "":
        return None
    try:
        return text_timestamp_to_ns(text)
    except (ValueError, OverflowError) as exc:
        raise _LineError(f"invalid timestamp: {text!r}") from exc
