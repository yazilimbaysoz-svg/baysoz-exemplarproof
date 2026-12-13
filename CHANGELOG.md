# Changelog — baysoz-exemplarproof

All notable changes are documented here.
Format follows Keep a Changelog; versioning follows Semantic Versioning.
Maintained by **Baysöz Labs** <baysozlabs@proton.me>.

## [1.0.0] — 2026-12-13

### Added

- Offline exemplar integrity and metric→trace link oracle for Prometheus/OpenMetrics text and
  OTLP/JSON metrics.
- 20 deterministic rules `EXM001`–`EXM020` covering identity validity, bucket membership,
  exemplar values, duplicate/reservoir pressure, label collisions, trace/span resolution,
  clock skew, bucket monotonicity, malformed input, and timestamp ordering.
- OTLP/JSON trace index (`--traces`) for link resolution, missing-span detection, and
  clock-skew checks, enriched with `service.name`.
- Classic histogram bucket mapping with inclusive `(previous_le, le]` semantics, `+Inf`
  handling, and `le` tolerance.
- OTLP exponential histogram parsing for identity, value, duplicate, and trace-link checks
  (explicit-bound bucket math is intentionally limited to classic histograms).
- Prometheus/OpenMetrics parser with quoted UTF-8 metric names, escaped labels, family-type
  resolution, and cumulative bucket tracking.
- Timestamp normalisation for Prometheus integer milliseconds and OpenMetrics float seconds.
- Strict JSON/TOML policy configuration with unknown-key and type rejection.
- Text, JSON (`baysoz-exemplarproof/report/v1`), and SARIF 2.1.0 renderers with deterministic
  sorting and SHA-256 `partialFingerprints`.
- CLI commands `scan` and `rules`, `--version`, directory expansion, multiple `--output`
  files, and exit codes `0`/`1`/`2`.
- Clean and adversarial example corpus.
- Unit and integration suite (89 tests) covering parsers, rules, configuration, reports,
  determinism, and CLI behaviour.
- GitHub Actions CI for Python 3.11, 3.12, and 3.13 with pytest, ruff, and semgrep.
- README, market research, architecture, plan, security policy, and MIT license with Baysöz
  Labs attribution.

### Security

- Zero runtime dependencies; no network, subprocess, eval, or dynamic import.
- Read-only input handling with explicit UTF-8 decoding and recoverable parser diagnostics.

[1.0.0]: https://github.com/yazilimbaysoz-svg/baysoz-exemplarproof/releases/tag/v1.0.0
