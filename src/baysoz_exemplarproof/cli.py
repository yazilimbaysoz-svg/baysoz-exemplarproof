"""Command-line interface for baysoz-exemplarproof.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from ._meta import PROJECT_NAME, PROJECT_URL, REPORT_SCHEMA, attribution, version_line
from .config import Config, load_config
from .errors import ExemplarProofError, InputError
from .model import Dataset
from .otlp_metrics import parse_otlp_metrics
from .otlp_traces import parse_otlp_traces
from .promtext import parse_prometheus_text
from .report import render, tool_info
from .rules import analyze, rule_catalog
from .util import detect_format, iter_input_files, read_text


def build_parser() -> argparse.ArgumentParser:
    """Construct the argument parser with full vendor attribution."""

    parser = argparse.ArgumentParser(
        prog=PROJECT_NAME,
        description=(
            "Offline exemplar integrity and metric-to-trace link oracle for Prometheus and "
            f"OpenTelemetry. By {attribution()}."
        ),
        epilog=(
            f"{PROJECT_NAME} is built and maintained by {attribution()}. "
            f"Project home: {PROJECT_URL}"
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=version_line(),
        help="print the version banner (includes Baysöz Labs attribution) and exit",
    )
    subcommands = parser.add_subparsers(dest="command", metavar="{scan,rules}")
    _add_scan(subcommands)
    _add_rules(subcommands)
    return parser


def _add_scan(subcommands: Any) -> None:
    scan = subcommands.add_parser(
        "scan",
        help="analyse metric inputs for exemplar and trace-link defects",
        description=(
            "Analyse OTLP/JSON metrics and Prometheus/OpenMetrics text for exemplar "
            f"integrity and metric-to-trace link defects. By {attribution()}."
        ),
        epilog=f"Exit codes: 0 pass, 1 policy failure, 2 input or usage error. {attribution()}",
    )
    scan.add_argument("paths", nargs="+", metavar="PATH", help="metric files or directories")
    scan.add_argument(
        "--traces",
        action="append",
        metavar="PATH",
        help="OTLP/JSON traces file used to verify exemplar-to-span links (repeatable)",
    )
    scan.add_argument("--config", metavar="PATH", help="JSON or TOML policy file")
    scan.add_argument(
        "--format",
        choices=("text", "json", "sarif"),
        default="text",
        help="report format (default: text)",
    )
    scan.add_argument("--output", metavar="PATH", help="write the report to a file")
    scan.add_argument(
        "--fail-on",
        choices=("error", "warning", "note", "none"),
        default=None,
        help="lowest severity that fails the gate (default: error)",
    )
    scan.add_argument("--max-age", type=float, default=None, metavar="SECONDS")
    scan.add_argument("--future-skew", type=float, default=None, metavar="SECONDS")
    scan.add_argument("--trace-clock-skew", type=float, default=None, metavar="SECONDS")
    scan.add_argument("--max-per-series", type=int, default=None, metavar="N")
    scan.add_argument("--max-per-bucket", type=int, default=None, metavar="N")
    scan.add_argument("--bucket-tolerance", type=float, default=None, metavar="VALUE")
    scan.add_argument(
        "--require-span-id",
        action="store_true",
        help="escalate missing span ids from note to error",
    )
    scan.add_argument(
        "--no-trace-links",
        action="store_true",
        help="disable exemplar-to-trace link verification",
    )
    scan.add_argument(
        "--no-bucket-bounds",
        action="store_true",
        help="disable classic histogram bucket-bound verification",
    )
    scan.add_argument(
        "--ignore",
        action="append",
        metavar="RULE[,RULE]",
        help="ignore one or more rule ids (repeatable)",
    )
    scan.set_defaults(handler=_cmd_scan)


def _add_rules(subcommands: Any) -> None:
    rules = subcommands.add_parser(
        "rules",
        help="list the deterministic rule catalog",
        description=f"List every deterministic check. By {attribution()}.",
        epilog=attribution(),
    )
    rules.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="catalog format (default: text)",
    )
    rules.set_defaults(handler=_cmd_rules)


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""

    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 2
    try:
        return int(handler(args))
    except ExemplarProofError as exc:
        print(f"{PROJECT_NAME}: error: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"{PROJECT_NAME}: error: {exc}", file=sys.stderr)
        return 2


def _cmd_rules(args: argparse.Namespace) -> int:
    catalog = rule_catalog()
    if args.format == "json":
        payload = {
            "schema": REPORT_SCHEMA,
            "tool": tool_info(),
            "rules": catalog,
        }
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        return 0
    lines = [
        f"{PROJECT_NAME} rule catalog — {attribution()}",
        f"{len(catalog)} deterministic checks",
        "",
    ]
    for rule in catalog:
        lines.append(
            f"{rule['id']}  {rule['default_severity']:<7} {rule['name']} — {rule['short']}"
        )
    lines.append("")
    lines.append(f"Project home: {PROJECT_URL}")
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


def _cmd_scan(args: argparse.Namespace) -> int:
    config = _resolved_config(args)
    files = iter_input_files(args.paths)
    if not files:
        raise InputError("no input files matched the supplied paths")
    dataset = Dataset()
    for path in files:
        text = read_text(path)
        uri = _display_path(path)
        if detect_format(text, path) == "otlp":
            dataset.merge(parse_otlp_metrics(text, uri))
        else:
            dataset.merge(parse_prometheus_text(text, uri))
    for trace_path in args.traces or []:
        text = read_text(trace_path)
        dataset.merge(parse_otlp_traces(text, _display_path(Path(trace_path))))
    analysis = analyze(dataset, config)
    output = render(analysis, args.format)
    if args.output:
        target = Path(args.output)
        try:
            target.write_text(output, encoding="utf-8")
        except OSError as exc:
            raise InputError(f"cannot write report {target}: {exc}") from exc
        print(f"{PROJECT_NAME}: wrote {target} ({args.format})", file=sys.stderr)
    else:
        sys.stdout.write(output)
    return 1 if analysis.failing() else 0


def _resolved_config(args: argparse.Namespace) -> Config:
    config = load_config(args.config)
    ignore = None
    if args.ignore:
        ignore = ",".join(args.ignore)
    overrides = {
        "fail_on": args.fail_on,
        "max_exemplar_age_s": args.max_age,
        "future_skew_s": args.future_skew,
        "trace_clock_skew_s": args.trace_clock_skew,
        "max_exemplars_per_series": args.max_per_series,
        "max_exemplars_per_bucket": args.max_per_bucket,
        "bucket_tolerance": args.bucket_tolerance,
        "require_span_id": True if args.require_span_id else None,
        "check_trace_links": False if args.no_trace_links else None,
        "check_bucket_bounds": False if args.no_bucket_bounds else None,
        "ignore": ignore,
    }
    return config.with_overrides(overrides)


def _display_path(path: Path) -> str:
    return str(path).replace("\\", "/")


if __name__ == "__main__":
    raise SystemExit(main())
