# Market research — exemplar integrity and metric→trace linkage

**Snapshot:** 2026-12-13
**Author:** Baysöz Labs <baysozlabs@proton.me>
**Project:** `baysoz-exemplarproof`

This document records the evidence that motivated the project, the competitive landscape,
the gap the tool fills, and the resulting design constraints. Star counts are a
point-in-time snapshot and move continuously; they are used only to show ecosystem scale,
not to rank projects.

## 1. Problem statement

An exemplar is a sampled measurement attached to a metric series that carries the trace and
span identifiers of the request that produced it. It is the mechanism that lets an operator
jump from "p99 latency is 800 ms" to the exact distributed trace that was slow.

The link is fragile:

- The trace id must be a canonical 32-character lowercase hex string.
- The span id must be a canonical 16-character lowercase hex string.
- The exemplar value must fall inside the histogram bucket it is attached to.
- The timestamp must be coherent with the sample and with the target span.
- The referenced trace and span must exist in the trace store.
- The host format must not silently coerce or drop the exemplar.

When any of these fail, backends generally accept the metric and discard or ignore the
exemplar. The dashboard stays green and the "view trace" action becomes a dead end. This is
a class of failure that is invisible without payload-level validation.

## 2. Ecosystem signals

### 2.1 Scale of the adjacent projects

| Project | Stars (snapshot) | Relevance |
| --- | --- | --- |
| `prometheus/prometheus` | ~68,400 | Defining implementation of exemplars in the Prometheus text format and remote write |
| `grafana/grafana` | ~78,500 | Primary consumer of exemplar-driven trace jumps in dashboards |
| `SigNoz/signoz` | ~32,800 | Open-source observability backend with metrics, traces, and exemplar UI |
| `VictoriaMetrics/VictoriaMetrics` | ~18,400 | High-volume metrics store with exemplar ingestion paths |
| `open-telemetry/opentelemetry-collector-contrib` | ~5,100 | Reference collector for OTLP → Prometheus and remote-write pipelines |
| `open-telemetry/opentelemetry-specification` | ~4,400 | Normative definitions for OTLP metrics, exemplars, and trace context |

The size of these projects shows that exemplars are used at scale, and that a defect in the
link is expensive to discover after ingestion.

### 2.2 Tracked pain points

The following are recurring, publicly tracked themes in the ecosystem. Titles are paraphrased
from project issue trackers and design discussions; this document deliberately avoids citing
specific issue numbers that may be renumbered, closed, or split.

- **Prometheus — "Make exemplars a stable feature".** Exemplars have remained behind feature
  flags and evolving storage/remote-write behaviour for multiple release cycles, which makes
  cross-version payload differences a real integration risk.
- **Prometheus — "Add exemplar support to rules".** Recording and alerting rules do not carry
  exemplars through the same path as scraped samples, so pipelines that rely on rules can
  lose the trace link.
- **Prometheus remote write — exemplar/sample correlation.** Remote-write consumers have
  reported exemplars that are not correlated with the samples they describe, especially when
  batching, sharding, or relabelling changes the series identity.
- **SigNoz — "Metric exemplars are never stored …".** A reported bug where exemplars produced
  by the collector are not persisted, leaving the UI without trace links even though the
  pipeline appears healthy.
- **OpenTelemetry Collector — delta exponential histograms, temporalities, and Prometheus
  remote-write exemplar attachment.** Repeated issues around histogram temporality and
  exemplar conversion show that format translation is a common source of link loss.

The common thread is not a single bug. It is the absence of a **pre-ingestion, payload-level,
deterministic validation gate** that can run in CI and answer one question: *will every
exemplar resolve to a real span?*

## 3. Competitive landscape

| Capability | `promtool` | `otelcol validate` | OTel Weaver | Backend ingest | Ad-hoc scripts | **baysoz-exemplarproof** |
| --- | --- | --- | --- | --- | --- | --- |
| Validates Prometheus text syntax | yes | no | partial | partial | varies | yes |
| Validates OTLP/JSON metric payloads | no | no | partial | yes | varies | yes |
| Checks exemplar bucket math | no | no | no | no | rarely | yes |
| Checks trace/span id canonical form | no | no | no | partial | rarely | yes |
| Cross-checks exemplars against trace data | no | no | no | online only | rarely | yes |
| Detects dangling trace/span links offline | no | no | no | online only | no | yes |
| Stable rule IDs | n/a | n/a | n/a | n/a | no | yes |
| SARIF output for code scanning | no | no | no | no | no | yes |
| Deterministic, network-free | yes | partial | partial | no | varies | yes |
| Strict, typo-proof policy file | n/a | n/a | n/a | n/a | no | yes |

Notes:

- `promtool check metrics` validates exposition and lint rules, but not exemplar-to-trace
  linkage or histogram bucket membership.
- `otelcol validate` validates collector configuration, not the telemetry payloads the
  collector emits.
- OTel Weaver focuses on schema and code generation; it is not a runtime payload gate.
- Backends validate on ingestion, after the bad payload has already left CI, and their
  handling differs by version and configuration.
- Custom scripts are common but are not deterministic, versioned, or reportable in SARIF.

## 4. Gap and positioning

**Gap:** there is no small, dependency-free, offline tool that treats exemplars as a
first-class contract between metrics and traces, validates that contract across both
Prometheus and OTLP representations, and reports failures in CI-native formats.

**Positioning:** `baysoz-exemplarproof` is a *contract oracle*, not a metrics linter and not a
backend. It consumes the same payloads that are about to be shipped, verifies the exemplar
contract, optionally joins against trace data, and exits non-zero with actionable locations.

This is deliberately narrow:

- It does not scrape, store, query, or visualise metrics.
- It does not replace `promtool`, the collector, or a backend validator.
- It does not attempt anomaly detection or probabilistic scoring.
- It does not call an LLM or any network service.

## 5. Users and jobs to be done

| Persona | Job | Value |
| --- | --- | --- |
| Platform / observability engineer | Gate collector or scrape output before rollout | Catch link loss before dashboards break |
| SRE | Audit an incident export for broken exemplars | Explain why trace jumps failed |
| Backend developer | Validate generated telemetry in unit/CI tests | Fail fast on malformed IDs and buckets |
| Vendor / integrator | Prove exemplar compatibility across versions | Replace ad-hoc scripts with a stable ruleset |
| Security / compliance reviewer | Run a read-only, offline checker on telemetry | No network or data exfiltration risk |

## 6. Design implications

The research directly shaped the implementation:

1. **Stable rule IDs (`EXM001`–`EXM020`)** so suppressions and dashboards survive releases.
2. **Three output formats** — text for humans, JSON for automation, SARIF 2.1.0 for GitHub
   code scanning and other SARIF consumers.
3. **Explicit exit codes** (`0` pass, `1` policy failure, `2` input/usage error) so CI can
   distinguish a real finding from a broken invocation.
4. **Strict configuration** — unknown keys are errors, because a silently ignored typo can
   disable a gate.
5. **Correct histogram math** — classic exemplar values are mapped to
   `(previous_bound, bound]` against validated explicit bounds; exponential histograms are
   parsed without inventing explicit-bound ranges, rather than assuming bucket layout.
6. **Canonical identity checks** — lowercase hex length and all-zero rejection for W3C trace
   context, because many backends reject or drop non-canonical ids.
7. **Optional trace join** — link and clock-skew checks are only meaningful when trace data is
   supplied, so they are opt-in via `--traces`.
8. **Determinism and offline operation** — sorted findings, SHA-256 fingerprints, no network,
   no subprocess, no dynamic execution.
9. **Zero runtime dependencies** — drops into minimal CI images and air-gapped environments.

## 7. Prior-project overlap check

The Baysöz Labs showcase inventory contains 100 repositories. None of them is an exemplar
integrity or metric→trace link oracle. Adjacent projects exist in metric cataloguing, trace
inspection, and telemetry linting, but they either operate online, require a backend, or do
not validate exemplar linkage. This project therefore adds a new, non-redundant capability
rather than repackaging an existing one.

## 8. Success criteria

- A clean corpus passes with exit `0` and zero findings.
- The adversarial corpus produces explainable findings for every rule family.
- Findings are byte-for-byte stable across runs and machines.
- JSON and SARIF outputs parse against their public schemas/consumers.
- The full suite, ruff, and semgrep gates pass with no suppressions.
- The tool runs with no network access and no third-party runtime packages.

## 9. References

Primary specifications and project documentation (stable, public):

- Prometheus exposition formats: <https://prometheus.io/docs/instrumenting/exposition_formats/>
- OpenMetrics specification: <https://github.com/OpenObservability/OpenMetrics>
- OpenTelemetry metrics data model: <https://opentelemetry.io/docs/specs/otel/metrics/data-model/>
- OpenTelemetry protocol (OTLP): <https://opentelemetry.io/docs/specs/otel/protocol/>
- W3C Trace Context: <https://www.w3.org/TR/trace-context/>
- SARIF 2.1.0: <https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html>

Star counts and issue themes were observed on 2026-12-13 and should be re-checked before
being quoted in external material.
