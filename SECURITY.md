# Security policy — baysoz-exemplarproof

**Baysöz Labs** <baysozlabs@proton.me>

## Supported versions

| Version | Supported |
| --- | --- |
| 1.x | yes |

## Reporting a vulnerability

Email **baysozlabs@proton.me** with:

- the affected version,
- a minimal reproducer or the malformed payload,
- the observed and expected behaviour,
- any relevant platform details.

Please do not open a public issue for a suspected vulnerability until it has been triaged.
We aim to acknowledge reports within a reasonable window and will coordinate disclosure.

## Threat model

`baysoz-exemplarproof` is a **read-only, offline analyser** for telemetry payloads.

Assets:

- The integrity of the CI gate (no false passes, no silent weakening).
- The confidentiality of the analysed telemetry.
- The integrity of the machine and the repository running the tool.

Trust boundaries:

- **Input files** are untrusted. They may be malformed, adversarial, truncated, or huge.
- **Configuration files** are trusted only after strict validation, but may still be
  attacker-influenced in a compromised repository.
- **The host environment** is trusted for the Python interpreter and standard library.
- **Network and external processes** are not used at all.

## Security properties

- Runtime uses the Python standard library only; no third-party packages.
- No network access, sockets, DNS, or HTTP clients.
- No `subprocess`, `os.system`, `eval`, `exec`, `pickle`, or dynamic imports.
- No file writes except the explicitly requested report via `--output`.
- Files are opened read-only with explicit UTF-8 decoding; decode errors become `InputError`
  (exit `2`).
- JSON and TOML are parsed with `json` and `tomllib`; configuration is never executed.
- Reports are plain text/JSON/SARIF; no templating, HTML rendering, or shell interpolation.
- Findings are deterministic and sorted; fingerprints are SHA-256 over stable fields.

## Handling untrusted input

Parsers are designed to recover rather than crash:

- A malformed fragment produces an `EXM019` diagnostic and scanning continues.
- Depth and recursion are not used for untrusted input traversal; nesting is handled
  iteratively.
- Very large inputs are bounded by available memory; run the tool in a CI container with
  appropriate memory limits if you process untrusted bulk data.
- Malformed timestamps, numeric overflows, and non-finite values are handled without
  exceptions escaping as tracebacks.

If you find an input that causes an unhandled exception, out-of-memory condition, or
pathological runtime, treat it as a robustness bug and report it.

## Supply chain

- The runtime has zero external dependencies.
- Development and CI tooling (`pytest`, `ruff`, `semgrep`) are installed from PyPI in CI.
- GitHub Actions use pinned major versions and read-only `contents` permission.
- No secrets, tokens, or credentials are required to run the tool.

## Out of scope

- Vulnerabilities in the source telemetry systems (Prometheus, OpenTelemetry, SigNoz, etc.).
- Issues that require a compromised Python interpreter or standard library.
- Backend-specific ingestion bugs that occur after the payload leaves CI.
- Denial of service through intentionally unbounded memory use when analysing attacker-sized
  files without host limits.

## Attribution

Security policy maintained by **Baysöz Labs** <baysozlabs@proton.me>.
