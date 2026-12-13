"""Deterministic, dependency-free helpers.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

import bisect
import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from .errors import InputError

_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_HEX16 = re.compile(r"^[0-9a-f]{16}$")
_ZERO32 = "0" * 32
_ZERO16 = "0" * 16
_METRIC_EXTENSIONS = frozenset(
    {".json", ".prom", ".txt", ".metrics", ".om", ".openmetrics", ".otlp"}
)


def read_text(path: str | Path) -> str:
    """Read a UTF-8 text file, raising InputError with a clear message."""

    target = Path(path)
    try:
        return target.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"cannot read {target}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise InputError(f"{target} is not valid UTF-8: {exc}") from exc


def load_json(text: str, uri: str) -> Any:
    """Parse JSON with precise error reporting."""

    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(f"{uri}:{exc.lineno}:{exc.colno}: invalid JSON: {exc.msg}") from exc


def is_valid_trace_id(value: str | None) -> bool:
    """Return True for a canonical 32-char lowercase hex, non-zero trace id."""

    return bool(value) and value != _ZERO32 and _HEX32.fullmatch(value) is not None


def is_valid_span_id(value: str | None) -> bool:
    """Return True for a canonical 16-char lowercase hex, non-zero span id."""

    return bool(value) and value != _ZERO16 and _HEX16.fullmatch(value) is not None


def to_ns(value: Any) -> int | None:
    """Normalise an OTLP nanosecond timestamp (int or numeric string) to int."""

    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        try:
            number = int(float(value))
        except (TypeError, ValueError, OverflowError):
            return None
    return number if number > 0 else None


def text_timestamp_to_ns(value: str) -> int:
    """Normalise Prometheus milliseconds or OpenMetrics float seconds to ns.

    Magnitude-based detection keeps one parser working across both dialects:
    epoch seconds (~1e9), epoch milliseconds (~1e12) and nanoseconds (~1e18).
    """

    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"invalid timestamp: {value!r}")
    magnitude = abs(number)
    if magnitude < 1e11:
        return int(round(number * 1_000_000_000))
    if magnitude < 1e15:
        return int(round(number * 1_000_000))
    return int(round(number))


def millis_to_ns(value: Any) -> int | None:
    """Convert a Prometheus millisecond timestamp to nanoseconds."""

    if value is None or value == "":
        return None
    try:
        millis = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return millis * 1_000_000 if millis >= 0 else None


def clean_id(value: Any) -> str | None:
    """Return a string id, or None when the value is absent/empty."""

    if value is None:
        return None
    text = str(value)
    return text if text else None


def series_key(metric_name: str, labels: Iterable[tuple[str, str]]) -> str:
    """Build a stable, display-safe series identity."""

    rendered = ",".join(
        f'{key}="{_escape_label(value)}"' for key, value in sorted(labels)
    )
    return f"{metric_name}{{{rendered}}}" if rendered else metric_name


def _escape_label(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace('"', '\\"')
    )


def attr_value_to_str(value: Any) -> str:
    """Render an OTLP AnyValue (camelCase or snake_case) deterministically."""

    if value is None:
        return ""
    if not isinstance(value, Mapping):
        return str(value)
    for key in ("stringValue", "string_value"):
        if key in value:
            return str(value[key])
    for key in ("intValue", "int_value"):
        if key in value:
            return str(value[key])
    for key in ("doubleValue", "double_value"):
        if key in value:
            return _format_number(value[key])
    for key in ("boolValue", "bool_value"):
        if key in value:
            return "true" if value[key] else "false"
    for key in ("bytesValue", "bytes_value"):
        if key in value:
            return str(value[key])
    for key in ("arrayValue", "array_value"):
        if key in value:
            array = value[key]
            values = array.get("values", []) if isinstance(array, Mapping) else []
            return json.dumps([attr_value_to_str(item) for item in values], ensure_ascii=False)
    for key in ("kvlistValue", "kvlist_value"):
        if key in value:
            kvlist = value[key]
            pairs = kvlist.get("values", []) if isinstance(kvlist, Mapping) else []
            rendered: dict[str, str] = {}
            for pair in pairs:
                if isinstance(pair, Mapping):
                    rendered[str(pair.get("key", ""))] = attr_value_to_str(pair.get("value"))
            return json.dumps(rendered, sort_keys=True, ensure_ascii=False)
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def attribute_pairs(items: Any) -> tuple[tuple[str, str], ...]:
    """Convert an OTLP KeyValue list into sorted key/value string pairs."""

    if not isinstance(items, list):
        return ()
    pairs: list[tuple[str, str]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        key = str(item.get("key", ""))
        if not key:
            continue
        pairs.append((key, attr_value_to_str(item.get("value"))))
    return tuple(sorted(pairs))


def _format_number(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if math.isnan(number):
        return "NaN"
    if math.isinf(number):
        return "Inf" if number > 0 else "-Inf"
    return format(number, ".17g")


def format_number(value: float | None) -> str:
    """Human-friendly finite/infinite float formatting for reports."""

    if value is None:
        return "none"
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return format(value, ".6g")


def fingerprint(*parts: object) -> str:
    """Compute a stable SHA-256 fingerprint over arbitrary parts."""

    payload = "\x1f".join(str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def iter_input_files(paths: Iterable[str | Path]) -> list[Path]:
    """Expand files and directories into a sorted, de-duplicated file list.

    Explicit files are kept even without a known extension. Directory scans only
    pick up recognised metric extensions. Display paths stay relative when the
    caller supplied relative paths, which keeps reports reproducible.
    """

    found: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            candidates = [
                candidate
                for candidate in sorted(path.rglob("*"))
                if candidate.is_file() and candidate.suffix.lower() in _METRIC_EXTENSIONS
            ]
        elif path.is_file():
            candidates = [path]
        else:
            raise InputError(f"no such file or directory: {path}")
        for candidate in candidates:
            identity = candidate.resolve()
            if identity in seen:
                continue
            seen.add(identity)
            found.append(candidate)
    return sorted(found, key=lambda item: str(item))


class LineLocator:
    """Map byte/codepoint offsets to 1-based line/column positions."""

    def __init__(self, text: str) -> None:
        self._text = text
        self._starts = [0]
        for index, char in enumerate(text):
            if char == "\n":
                self._starts.append(index + 1)
        self._cursor = 0

    def locate(self, needle: str) -> tuple[int, int]:
        """Find the next occurrence of needle and return (line, column)."""

        if not needle:
            return (1, 1)
        quoted = f'"{needle}"'
        index = self._text.find(quoted, self._cursor)
        if index < 0:
            index = self._text.find(quoted)
        if index < 0:
            return (1, 1)
        self._cursor = index + len(quoted)
        line = bisect.bisect_right(self._starts, index)
        column = index - self._starts[line - 1] + 1
        return (line, column)


def detect_format(text: str, path: str | Path | None = None) -> str:
    """Detect OTLP JSON versus Prometheus text from suffix and content.

    A ``.json``/``.otlp`` suffix is authoritative so a JSON document that decodes
    to ``null`` fails as an input error instead of being mistaken for a single
    malformed Prometheus line.
    """

    suffix = Path(path).suffix.lower() if path is not None else ""
    if suffix in {".json", ".otlp"}:
        return "otlp"
    if suffix in {".prom", ".metrics", ".om", ".openmetrics"}:
        return "promtext"
    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith("{") or stripped.startswith("["):
        return "otlp"
    return "promtext"
