"""baysoz-exemplarproof — offline exemplar integrity and metric-to-trace link oracle.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

from ._meta import (
    PROJECT_NAME,
    PROJECT_URL,
    REPORT_SCHEMA,
    VENDOR,
    VENDOR_EMAIL,
    __version__,
    attribution,
    version_line,
)
from .config import Config, load_config
from .errors import ConfigError, ExemplarProofError, InputError
from .model import Analysis, Dataset, Exemplar, Finding, Location, Severity, Span
from .otlp_metrics import parse_otlp_metrics
from .otlp_traces import parse_otlp_traces
from .promtext import parse_prometheus_text
from .report import render, render_json, render_sarif, render_text
from .rules import RULES, Analyzer, Rule, analyze, rule_catalog

__all__ = [
    "PROJECT_NAME",
    "PROJECT_URL",
    "REPORT_SCHEMA",
    "RULES",
    "VENDOR",
    "VENDOR_EMAIL",
    "Analysis",
    "Analyzer",
    "Config",
    "ConfigError",
    "Dataset",
    "Exemplar",
    "ExemplarProofError",
    "Finding",
    "InputError",
    "Location",
    "Rule",
    "Severity",
    "Span",
    "__version__",
    "analyze",
    "attribution",
    "load_config",
    "parse_otlp_metrics",
    "parse_otlp_traces",
    "parse_prometheus_text",
    "render",
    "render_json",
    "render_sarif",
    "render_text",
    "rule_catalog",
    "version_line",
]
