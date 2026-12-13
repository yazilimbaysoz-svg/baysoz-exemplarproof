"""CLI integration tests. Baysöz Labs <baysozlabs@proton.me>."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from baysoz_exemplarproof.cli import main

from .helpers import (
    ATTRIBUTION,
    BASE_MS,
    EX_MS,
    SPAN_1,
    SPAN_ABSENT,
    TRACE_1,
    TRACE_3,
    exemplar,
    hist_metric,
    hist_point,
    otlp_text,
    run_cli,
    span,
    traces_text,
    write,
)

CLEAN_PROM = "\n".join(
    [
        "# TYPE c counter",
        f'c_total 1 {BASE_MS} # {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 1 {EX_MS}',
    ]
)

ARGV_ERROR = 2


def _bad_prom(exemplar_body: str | None = None) -> str:
    body = exemplar_body or f'trace_id="BAD",span_id="{SPAN_1}"'
    return (
        "# TYPE c counter\n"
        f'c_total 1 {BASE_MS} # {{{body}}} 1 {EX_MS}'
    )


def test_version_includes_attribution(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--version"])
    assert raised.value.code == 0
    captured = capsys.readouterr()
    assert "baysoz-exemplarproof 1.0.0" in captured.out
    assert ATTRIBUTION in captured.out


def test_help_includes_attribution(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--help"])
    assert raised.value.code == 0
    captured = capsys.readouterr()
    assert "usage:" in captured.out
    assert ATTRIBUTION in captured.out


def test_no_command_prints_help_and_returns_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([]) == ARGV_ERROR
    assert "usage:" in capsys.readouterr().out


def test_rules_text() -> None:
    code, out, _ = run_cli(["rules"])
    assert code == 0
    assert "EXM020" in out
    assert ATTRIBUTION in out


def test_rules_json() -> None:
    code, out, _ = run_cli(["rules", "--format", "json"])
    assert code == 0
    payload = json.loads(out)
    assert len(payload["rules"]) == 20
    assert payload["tool"]["vendor"] == "Baysöz Labs"


def test_scan_clean_passes(tmp_path: Path) -> None:
    path = write(tmp_path, "clean.prom", CLEAN_PROM)
    code, out, _ = run_cli(["scan", path])
    assert code == 0
    assert "Result : PASS" in out


def test_scan_bad_fails(tmp_path: Path) -> None:
    path = write(tmp_path, "bad.prom", _bad_prom())
    code, out, _ = run_cli(["scan", path])
    assert code == 1
    assert "Result : FAIL" in out


def test_fail_on_none_never_fails(tmp_path: Path) -> None:
    path = write(tmp_path, "bad.prom", _bad_prom())
    code, _, _ = run_cli(["scan", path, "--fail-on", "none"])
    assert code == 0


def test_ignore_suppresses_failure(tmp_path: Path) -> None:
    path = write(tmp_path, "bad.prom", _bad_prom())
    code, out, _ = run_cli(["scan", path, "--ignore", "EXM001"])
    assert code == 0
    assert "No exemplar integrity findings." in out


def test_json_output_file(tmp_path: Path) -> None:
    source = write(tmp_path, "bad.prom", _bad_prom())
    target = tmp_path / "report.json"
    code, out, err = run_cli(
        ["scan", source, "--format", "json", "--output", str(target)]
    )
    assert code == 1
    assert out == ""
    assert "wrote" in err
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["findings"][0]["rule"]["id"] == "EXM001"


def test_directory_scan_filters_extensions(tmp_path: Path) -> None:
    source_dir = tmp_path / "inputs"
    write(source_dir, "a.prom", CLEAN_PROM)
    write(
        source_dir,
        "b.json",
        otlp_text([hist_metric("latency", [hist_point([exemplar()])])]),
    )
    write(source_dir, "notes.md", "ignored")
    code, out, _ = run_cli(["scan", str(source_dir), "--format", "json"])
    assert code == 0
    payload = json.loads(out)
    assert len(payload["summary"]["inputs"]["files"]) == 2
    assert payload["summary"]["inputs"]["metrics"] == 2


def test_missing_path_is_usage_error(tmp_path: Path) -> None:
    code, _, err = run_cli(["scan", str(tmp_path / "missing.prom")])
    assert code == ARGV_ERROR
    assert "error" in err


def test_invalid_config_is_usage_error(tmp_path: Path) -> None:
    source = write(tmp_path, "clean.prom", CLEAN_PROM)
    config = write(tmp_path, "policy.json", json.dumps({"fail_on": "fatal"}))
    code, _, err = run_cli(["scan", source, "--config", config])
    assert code == ARGV_ERROR
    assert "fail_on" in err


def test_malformed_json_is_usage_error(tmp_path: Path) -> None:
    source = write(tmp_path, "bad.json", "{not json")
    code, _, err = run_cli(["scan", source])
    assert code == ARGV_ERROR
    assert "invalid JSON" in err


def test_traces_mismatch_is_usage_error(tmp_path: Path) -> None:
    source = write(tmp_path, "clean.prom", CLEAN_PROM)
    wrong_traces = write(
        tmp_path, "traces.json", otlp_text([hist_metric("latency", [])])
    )
    code, _, err = run_cli(["scan", source, "--traces", wrong_traces])
    assert code == ARGV_ERROR
    assert "metrics document" in err


def test_trace_link_toggle(tmp_path: Path) -> None:
    source = write(
        tmp_path,
        "dangling.prom",
        _bad_prom(f'trace_id="{TRACE_3}",span_id="{SPAN_ABSENT}"'),
    )
    traces = write(tmp_path, "traces.json", traces_text([span()]))
    code, _, _ = run_cli(
        ["scan", source, "--traces", traces, "--fail-on", "warning"]
    )
    assert code == 1
    code, out, _ = run_cli(
        ["scan", source, "--traces", traces, "--fail-on", "warning", "--no-trace-links"]
    )
    assert code == 0
    assert "Result : PASS" in out


def test_require_span_id_escalates_note(tmp_path: Path) -> None:
    source = write(tmp_path, "missing-span.prom", _bad_prom(f'trace_id="{TRACE_1}"'))
    code, _, _ = run_cli(["scan", source])
    assert code == 0
    code, _, _ = run_cli(["scan", source, "--require-span-id"])
    assert code == 1


def test_bucket_tolerance_flag(tmp_path: Path) -> None:
    text = "\n".join(
        [
            "# TYPE h histogram",
            f'h_bucket{{le="0.1"}} 1 {BASE_MS} '
            f'# {{trace_id="{TRACE_1}",span_id="{SPAN_1}"}} 0.75 {EX_MS}',
            f'h_bucket{{le="+Inf"}} 2 {BASE_MS}',
        ]
    )
    source = write(tmp_path, "bucket.prom", text)
    code, _, _ = run_cli(["scan", source])
    assert code == 1
    code, _, _ = run_cli(["scan", source, "--bucket-tolerance", "1.0"])
    assert code == 0


def test_sarif_output(tmp_path: Path) -> None:
    source = write(tmp_path, "bad.prom", _bad_prom())
    code, out, _ = run_cli(["scan", source, "--format", "sarif"])
    assert code == 1
    payload = json.loads(out)
    assert payload["version"] == "2.1.0"
    assert payload["runs"][0]["results"][0]["ruleId"] == "EXM001"


def test_toml_config_is_honoured(tmp_path: Path) -> None:
    source = write(tmp_path, "bad.prom", _bad_prom())
    config = write(tmp_path, "policy.toml", 'fail_on = "none"\n')
    code, out, _ = run_cli(["scan", source, "--config", config])
    assert code == 0
    assert "Result : PASS" in out
