# Architecture — baysoz-exemplarproof

**Baysöz Labs** <baysozlabs@proton.me>

## 1. Goals and non-goals

### Goals

- Validate exemplar integrity in OTLP/JSON metrics and Prometheus/OpenMetrics text.
- Verify that exemplars resolve to real traces and spans when trace data is supplied.
- Produce deterministic human, JSON, and SARIF 2.1.0 reports.
- Run fully offline with the Python standard library only.
- Expose a stable library API alongside the CLI.

### Non-goals

- Scraping, storing, querying, or visualising telemetry.
- Replacing `promtool`, the OpenTelemetry Collector, or a backend.
- Network calls, subprocess execution, dynamic imports, or LLM use.
- Probabilistic or anomaly-based scoring. Every rule is deterministic.

## 2. High-level flow

```text
                 ┌───────────────────────────┐
 OTLP/JSON ─────▶│ otlp_metrics.parse_...    │──┐
 Prom text  ─────▶│ promtext.parse_...        │──┼──▶ Dataset
 OTLP traces ────▶│ otlp_traces.parse_...     │──┘   (model.py)
                 └───────────────────────────┘
                                                       │
                                                       ▼
                                              rules.analyze(dataset, config)
                                                       │
                                                       ▼
                                                  Analysis
                                                       │
                         ┌─────────────────────────────┼─────────────────────────────┐
                         ▼                             ▼                             ▼
                  report.render_text          report.render_json            report.render_sarif
                         │                             │                             │
                         └─────────────────────────────┴─────────────────────────────┘
                                                       │
                                                       ▼
                                                  cli.main
                                        (exit 0 / 1 / 2, optional --output)
```

Every stage is a pure function of its inputs. There is no global mutable state.

## 3. Modules

| Module | Responsibility |
| --- | --- |
| `_meta.py` | Version, vendor, canonical URL, report schema id, SARIF tool metadata. Single source of attribution. |
| `errors.py` | `InputError` (exit 2) and `ConfigError` (exit 2) with stable messages. |
| `util.py` | SHA-256 helpers, severity rank, OTLP `AnyValue` decoding, nanosecond normalisation, `LineLocator` for human-readable locations. |
| `model.py` | Frozen dataclasses: `Exemplar`, `Span`, `ParseIssue`, `Dataset`, `Location`, `Finding`, `Analysis`, plus `Severity`. |
| `otlp_metrics.py` | Parses OTLP/JSON metric envelopes (camelCase and snake_case), flattens points, and maps exemplar values to classic histogram buckets with explicit bounds. |
| `promtext.py` | Parses Prometheus/OpenMetrics text with an escape-aware tokeniser, resolves family types, computes bucket ranges, and records parse diagnostics. |
| `otlp_traces.py` | Indexes spans by trace id and span id with start/end times and service name. |
| `config.py` | Loads and validates strict JSON/TOML policy; rejects unknown keys and wrong types. |
| `rules.py` | Static 20-rule catalog (`RULES`) and the `analyze` engine that emits sorted, deduplicated `Finding` objects. |
| `report.py` | Renders `Analysis` to text, JSON (`baysoz-exemplarproof/report/v1`), and SARIF 2.1.0. |
| `cli.py` | `scan` and `rules` commands, configuration overrides, input expansion, output writing, exit-code mapping. |
| `__main__.py` | Enables `python -m baysoz_exemplarproof`. |

## 4. Data model

```text
Dataset
├── exemplars: list[Exemplar]        # one per exemplar occurrence
├── spans_by_trace: dict[str, dict[str, Span]]
├── metric_kinds: dict[str, str]      # metric -> counter/histogram/gauge/...
├── metrics_scanned: int
├── samples_scanned: int
├── diagnostics: list[ParseIssue]     # feeds EXM019
├── files_scanned: list[str]
├── trace_inputs: int                # number of trace documents supplied
└── probes: list[str]                 # non-sensitive invocation context

Exemplar
├── metric, series_labels, value
├── timestamp_ns, sample_timestamp_ns
├── trace_id, span_id
├── filtered_labels
├── bucket_le                       # inclusive upper bound, None if unknown
├── metric_type, component, origin
└── location (path, line, column)

Finding
├── rule (Rule), severity, message
├── location, metric, series
└── fingerprint (SHA-256 of stable fields)
```

`Dataset` deliberately stores only what rules need. Parsers never raise on a single bad
fragment; they record a diagnostic and continue, so one malformed line cannot hide the rest
of the payload.

## 5. Parsing contracts

### 5.1 OTLP/JSON metrics

- Root may be a single envelope or a list of envelopes.
- Field names accept both `camelCase` and `snake_case`.
- Numbers may be JSON numbers or numeric strings (including `"NaN"`, `"Infinity"`).
- `timeUnixNano`, `startTimeUnixNano`, and exemplar timestamps are decoded through
  `to_ns`, which treats `0` as *unset* (`None`).
- Classic histogram exemplars are mapped with `bucket_for(value, explicit_bounds)`:
  the result is the first upper bound `b` with `value <= b`, else `+Inf`.
  `bucketCounts` are **per-bucket** in OTLP and are therefore not treated as cumulative.
- Explicit bounds must be finite and strictly increasing; invalid bounds are reported through
  `EXM019` and bucket-bound checks are skipped for that point.
- Exponential histograms are parsed for identity and link checks, but no explicit-bound bucket
  math is invented for them, because their scale/offset representation has no direct
  `previous_le`/`le` pair.
- The data type is recorded per metric and used by `EXM004`.
- Unknown metric shapes produce an `EXM019` diagnostic rather than being ignored.

### 5.2 Prometheus / OpenMetrics text

- `# HELP` and `# TYPE` establish family metadata; `# TYPE` is applied to samples that
  follow it, matching the exposition formats.
- Metric names may be quoted (UTF-8) and contain dots.
- Label values are unescaped (`\\`, `\"`, `\n`).
- A `{__name__="x",...}` selector is resolved to metric name `x`; other labels remain.
- A sample line is scanned at brace depth zero for a `#` followed by `{`; the text before it
  is the sample, and the remainder is the exemplar block.
- Histogram components (`_bucket`, `_sum`, `_count`, `_created`) are derived from the resolved
  family name and `le`.
- Bucket ranges are `(previous_le, le]`, where the previous bound is the next smaller
  distinct `le` observed in the series. `+Inf` is the final bucket.
- Bucket counts are cumulative in the Prometheus text format; `EXM017` checks monotonicity
  only for this dialect and only for series that carry exemplars.
- Timestamps are normalised from Prometheus integer milliseconds or OpenMetrics float seconds
  to nanoseconds by magnitude:
  `< 1e11` → seconds, `< 1e15` → milliseconds, otherwise nanoseconds.
- Repeated samples within one series are tracked to detect out-of-order exemplars (`EXM020`).
- A malformed line becomes an `EXM019` diagnostic with its 1-based line and column.

### 5.3 OTLP/JSON traces

- `resourceSpans[].resource.attributes` supplies `service.name`.
- `scopeSpans[].spans[]` supplies `traceId`, `spanId`, `startTimeUnixNano`, and
  `endTimeUnixNano`.
- Both camelCase and snake_case are accepted.
- The index powers `EXM012` (missing trace), `EXM013` (missing span), and `EXM014` (clock
  skew), and enriches messages with the service name.

## 6. Rule engine

`rules.analyze(dataset, config)` runs a fixed sequence of checks:

1. Build trace indexes and per-series counters.
2. For each exemplar, run identity, bucket, value, attribute, type, duplicate, timestamp, and
   link checks, subject to configuration toggles and `ignore`.
3. Emit `EXM016` (reservoir overflow) once per over-budget series.
4. Emit `EXM017` once per series with non-monotonic cumulative buckets.
5. Emit `EXM019` for every parser diagnostic.
6. Emit `EXM020` for out-of-order Prometheus exemplar timestamps.

Findings are deduplicated by SHA-256 fingerprint and sorted by severity rank, path, line,
column, rule id, and message. Fingerprints cover rule id, location, metric, series, message,
and non-sensitive identifiers, and are emitted in SARIF `partialFingerprints`.

Policy evaluation compares the highest emitted severity against `fail_on`
(`error` > `warning` > `note` > `none`).

## 7. Exit codes and error handling

| Condition | Behaviour |
| --- | --- |
| Unknown command, bad flag, missing path | `InputError` → message on stderr → exit `2` |
| Unreadable file, invalid JSON/TOML, empty document | `InputError` → exit `2` |
| Invalid or unknown config key/type | `ConfigError` → exit `2` |
| Findings at or above `fail_on` | Report → exit `1` |
| No findings at or above `fail_on` | Report → exit `0` |

Parser-recoverable problems never crash the process; they become `EXM019` findings.

## 8. Determinism

- No clocks, randomness, network, or environment-dependent ordering affect findings.
- File expansion is deterministic and de-duplicated.
- All output collections are explicitly sorted.
- JSON keys are emitted in a fixed order with `sort_keys` disabled but constructed
  deterministically; SARIF arrays are sorted with the same comparator as text findings.
- Timestamps inside reports are taken from the analysed data, not from wall-clock time.

## 9. Security posture

- Standard library only at runtime; no third-party imports.
- No `eval`, `exec`, `pickle`, `subprocess`, `socket`, or dynamic import.
- Inputs are opened read-only with explicit UTF-8 decoding; malformed encoding is an
  `InputError`.
- File paths are echoed as provided; report contents do not include file bodies.
- Policy files are parsed with `json`/`tomllib`, not executed.
- SARIF locations are plain strings; no HTML or template rendering is involved.
- See `SECURITY.md` for the threat model and reporting process.

## 10. Extension points

To add a rule:

1. Add a `Rule` to `RULES` in `rules.py` with the next unused `EXM` id.
2. Implement the check in `analyze`, respecting `cfg.ignore` and feature toggles.
3. Add a fixture in `tests/helpers.py` and a positive/negative test in `tests/test_rules.py`.
4. Document the rule in `README.md` and add a `CHANGELOG.md` entry.

To add an input format, implement a parser that returns or merges into a `Dataset` and wire it
into `cli.scan`. Keep diagnostics non-fatal and line-addressable.

## 11. Testing strategy

- `tests/test_parsers.py` — OTLP and Prometheus parsing, bucket math, escapes, timestamp
  dialects, exponential histograms, trace indexing.
- `tests/test_rules.py` — every rule, severities, toggles, ignors, trace links, clock skew,
  reservoir and ordering behaviour.
- `tests/test_reports.py` — JSON schema shape, SARIF rules/results/fingerprints, text
  rendering, determinism.
- `tests/test_config.py` — JSON/TOML loading, unknown-key rejection, type validation.
- `tests/test_cli.py` — exit codes, formats, output files, directories, `rules`,
  `--version`, `--help`.
- `tests/helpers.py` — shared canonical ids, timestamps, and payload builders.

The suite runs on Python 3.11, 3.12, and 3.13 in CI, alongside ruff and semgrep.

## 12. Known limitations

- Prometheus exemplar timestamps are normalised by magnitude; a deliberately tiny relative
  timestamp (for example `1000`) is interpreted as seconds, not milliseconds.
- OTLP `bucketCounts` validity is not independently checked against `count`; the tool focuses
  on exemplar linkage and bucket membership.
- Trace join is a point-in-time check against the supplied trace document; it does not query a
  live trace store.
- Exponential histograms are accepted and their exemplars are checked for identity,
  values, duplicates, and trace links, but they are not mapped to explicit bucket bounds.
- The tool validates payloads, not transport: it does not test remote-write, gRPC, or HTTP
  behaviour.

## 13. Attribution

Designed, implemented, and documented by **Baysöz Labs** <baysozlabs@proton.me>.
MIT licensed, 2026.
