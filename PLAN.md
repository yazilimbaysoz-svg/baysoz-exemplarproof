# Plan — baysoz-exemplarproof

**Baysöz Labs** <baysozlabs@proton.me>
**Status:** 1.0.0 complete; maintenance mode.

## 1. Objective

Ship a production-grade, offline Python CLI/library that validates exemplar integrity and
metric→trace linkage for Prometheus/OpenMetrics and OTLP/JSON, with deterministic text, JSON,
and SARIF reports, full documentation, and passing quality gates.

## 2. Scope

In scope:

- OTLP/JSON metrics (classic and exponential histograms, sums, gauges, summaries);
  explicit-bound bucket math applies to classic histograms.
- Prometheus and OpenMetrics text (histograms, counters, escapes, quoted names).
- OTLP/JSON trace index for link and clock-skew verification.
- 20 deterministic rules with stable IDs.
- Strict JSON/TOML policy configuration.
- Text, JSON, and SARIF 2.1.0 output.
- CLI (`scan`, `rules`) and importable library API.
- Docs, CI, attribution, and release metadata.

Out of scope:

- Network scraping, storage, querying, or visualisation.
- Replacing `promtool`, the OpenTelemetry Collector, or backend validators.
- Machine learning, anomaly detection, or any non-deterministic scoring.
- Remote-write, gRPC, or HTTP transport behaviour.

## 3. Milestones

| # | Milestone | Status |
| --- | --- | --- |
| 1 | Confirm niche and prior-project non-overlap | done |
| 2 | Define 20-rule contract and severities | done |
| 3 | Implement data model and utilities | done |
| 4 | Implement OTLP/JSON metrics parser | done |
| 5 | Implement Prometheus/OpenMetrics parser | done |
| 6 | Implement OTLP/JSON trace index | done |
| 7 | Implement rule engine and policy config | done |
| 8 | Implement text/JSON/SARIF renderers | done |
| 9 | Implement CLI and exit-code mapping | done |
| 10 | Build clean and adversarial example corpus | done |
| 11 | Write unit and integration tests | done |
| 12 | Write README, market research, architecture, security, changelog | done |
| 13 | Add CI workflow (tests, ruff, semgrep) | done |
| 14 | Pass local quality gates | done |
| 15 | Run live adversarial validation | done |
| 16 | Publish repository and record factory result | pending |

## 4. Quality gates

```bash
uv venv
uv pip install -e .
uv pip install pytest
uv run pytest -q
ruff check --select E,F,W,S,B .
semgrep --config p/default --error .
```

Acceptance:

- All tests pass on Python 3.11, 3.12, and 3.13.
- Ruff reports zero findings for `E,F,W,S,B`.
- Semgrep `p/default` reports zero blocking findings.
- Clean corpus exits `0` with zero findings.
- Adversarial corpus produces explainable findings for every rule family.
- JSON and SARIF outputs parse and contain stable fingerprints.

## 5. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Dialect differences (Prometheus ms vs OpenMetrics seconds) | Magnitude-based timestamp normalisation, covered by tests |
| OTLP field naming drift (camelCase vs snake_case) | Both accepted everywhere; tests exercise both |
| Histogram bucket off-by-one | `(previous_le, le]` mapping and `+Inf` handling; targeted tests |
| Silent config typos weakening a gate | Strict loader rejects unknown keys and wrong types |
| Non-deterministic reports | Sorted collections and SHA-256 fingerprints; determinism tests |
| Malformed input hiding other findings | Recoverable parser diagnostics (`EXM019`), continue scanning |
| Dependency or network creep | Standard library only; no network/subprocess/eval by design |

## 6. Verification log

- Unit suite: 89 tests passing.
- Ruff: zero findings.
- Semgrep `p/default`: zero findings.
- Clean corpus: 0 findings, exit `0`.
- Adversarial corpus: 30 findings across identity, bucket, value, link, ordering, and
  reservoir families, exit `1`.
- JSON report parses; SARIF report parses and includes tool metadata, rules, results, and
  `partialFingerprints`.
- `--version`, `--help`, and `rules` display Baysöz Labs attribution.

## 7. Maintenance

- Re-check upstream exemplar changes (Prometheus, OpenTelemetry, SigNoz) each release.
- Add rules only with new stable `EXM` ids; never renumber existing ids.
- Keep the runtime dependency set empty.
- Keep CI green on the three supported Python minors.
- Follow `SECURITY.md` for vulnerability reports and `CHANGELOG.md` for release notes.
