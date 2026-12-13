"""Policy configuration loading and validation.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

import json
import math
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .errors import ConfigError

_FAIL_ON = frozenset({"error", "warning", "note", "none"})
_FIELDS = frozenset(
    {
        "fail_on",
        "max_exemplar_age_s",
        "future_skew_s",
        "trace_clock_skew_s",
        "max_exemplars_per_series",
        "max_exemplars_per_bucket",
        "bucket_tolerance",
        "require_span_id",
        "check_trace_links",
        "check_bucket_bounds",
        "ignore",
    }
)


@dataclass(frozen=True, slots=True)
class Config:
    """Deterministic policy for the exemplar rule engine."""

    fail_on: str = "error"
    max_exemplar_age_s: float = 3600.0
    future_skew_s: float = 300.0
    trace_clock_skew_s: float = 300.0
    max_exemplars_per_series: int = 100
    max_exemplars_per_bucket: int = 1
    bucket_tolerance: float = 0.0
    require_span_id: bool = False
    check_trace_links: bool = True
    check_bucket_bounds: bool = True
    ignore: tuple[str, ...] = ()

    def with_overrides(self, overrides: dict[str, Any]) -> Config:
        """Return a copy with validated, non-None CLI overrides applied."""

        filtered = {key: value for key, value in overrides.items() if value is not None}
        for key in filtered:
            if key not in _FIELDS:
                raise ConfigError(f"unknown policy key: {key}")
        return replace(self, **_normalise(filtered))

    def to_dict(self) -> dict[str, Any]:
        return {
            "fail_on": self.fail_on,
            "max_exemplar_age_s": self.max_exemplar_age_s,
            "future_skew_s": self.future_skew_s,
            "trace_clock_skew_s": self.trace_clock_skew_s,
            "max_exemplars_per_series": self.max_exemplars_per_series,
            "max_exemplars_per_bucket": self.max_exemplars_per_bucket,
            "bucket_tolerance": self.bucket_tolerance,
            "require_span_id": self.require_span_id,
            "check_trace_links": self.check_trace_links,
            "check_bucket_bounds": self.check_bucket_bounds,
            "ignore": list(self.ignore),
        }


def load_config(path: str | Path | None) -> Config:
    """Load a JSON or TOML policy file, or return defaults when path is None."""

    if path is None:
        return Config()
    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read config {target}: {exc}") from exc
    suffix = target.suffix.lower()
    try:
        if suffix == ".toml":
            data = tomllib.loads(raw)
        else:
            data = json.loads(raw)
    except (tomllib.TOMLDecodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"invalid config {target}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"config {target} must contain an object at the top level")
    unknown = sorted(set(data) - _FIELDS)
    if unknown:
        raise ConfigError(f"unknown config key(s): {', '.join(unknown)}")
    return Config(**_normalise(data))


def _normalise(data: dict[str, Any]) -> dict[str, Any]:
    normalised: dict[str, Any] = {}
    if "fail_on" in data:
        value = data["fail_on"]
        if not isinstance(value, str):
            raise ConfigError("fail_on must be a string")
        fail_on = value.lower()
        if fail_on not in _FAIL_ON:
            raise ConfigError(f"fail_on must be one of {sorted(_FAIL_ON)}")
        normalised["fail_on"] = fail_on
    for key in (
        "max_exemplar_age_s",
        "future_skew_s",
        "trace_clock_skew_s",
        "bucket_tolerance",
    ):
        if key in data:
            normalised[key] = _non_negative_float(key, data[key])
    for key in ("max_exemplars_per_series", "max_exemplars_per_bucket"):
        if key in data:
            normalised[key] = _non_negative_int(key, data[key])
    for key in ("require_span_id", "check_trace_links", "check_bucket_bounds"):
        if key in data:
            if not isinstance(data[key], bool):
                raise ConfigError(f"{key} must be a boolean")
            normalised[key] = data[key]
    if "ignore" in data:
        normalised["ignore"] = _rule_list(data["ignore"])
    return normalised


def _non_negative_float(key: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{key} must be a number")
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ConfigError(f"{key} must be a finite non-negative number")
    return number


def _non_negative_int(key: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{key} must be an integer")
    if value < 0:
        raise ConfigError(f"{key} must be non-negative")
    return value


def _rule_list(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        items = value.split(",")
    elif isinstance(value, (list, tuple)):
        items = [str(item) for item in value]
    else:
        raise ConfigError("ignore must be a string or list of rule ids")
    return tuple(sorted({item.strip().upper() for item in items if item.strip()}))
