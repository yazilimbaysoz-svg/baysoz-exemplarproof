"""Policy configuration tests. Baysöz Labs <baysozlabs@proton.me>."""

from __future__ import annotations

import json

import pytest

from baysoz_exemplarproof.config import Config, load_config
from baysoz_exemplarproof.errors import ConfigError

from .helpers import write


def test_defaults_are_offline_and_strict() -> None:
    config = Config()
    assert config.fail_on == "error"
    assert config.check_trace_links is True
    assert config.check_bucket_bounds is True
    assert config.to_dict()["max_exemplars_per_bucket"] == 1


def test_load_none_returns_defaults() -> None:
    assert load_config(None) == Config()


def test_load_json_config(tmp_path) -> None:
    path = write(
        tmp_path,
        "policy.json",
        json.dumps({"fail_on": "warning", "max_exemplars_per_series": 5, "ignore": "exm001"}),
    )
    config = load_config(path)
    assert config.fail_on == "warning"
    assert config.max_exemplars_per_series == 5
    assert config.ignore == ("EXM001",)


def test_load_toml_config(tmp_path) -> None:
    path = write(
        tmp_path,
        "policy.toml",
        'fail_on = "note"\ncheck_bucket_bounds = false\nignore = ["EXM002", "EXM003"]\n',
    )
    config = load_config(path)
    assert config.fail_on == "note"
    assert config.check_bucket_bounds is False
    assert config.ignore == ("EXM002", "EXM003")


def test_unknown_key_is_rejected(tmp_path) -> None:
    path = write(tmp_path, "policy.json", json.dumps({"fail_on": "error", "bogus": 1}))
    with pytest.raises(ConfigError):
        load_config(path)


def test_invalid_fail_on_is_rejected(tmp_path) -> None:
    path = write(tmp_path, "policy.json", json.dumps({"fail_on": "fatal"}))
    with pytest.raises(ConfigError):
        load_config(path)


def test_negative_numbers_are_rejected(tmp_path) -> None:
    path = write(tmp_path, "policy.json", json.dumps({"max_exemplar_age_s": -1}))
    with pytest.raises(ConfigError):
        load_config(path)


def test_wrong_types_are_rejected(tmp_path) -> None:
    path = write(tmp_path, "policy.json", json.dumps({"require_span_id": "yes"}))
    with pytest.raises(ConfigError):
        load_config(path)


def test_invalid_json_is_rejected(tmp_path) -> None:
    path = write(tmp_path, "policy.json", "{not json")
    with pytest.raises(ConfigError):
        load_config(path)


def test_with_overrides_ignores_none_and_validates() -> None:
    config = Config().with_overrides({"fail_on": "warning", "max_age": None})
    assert config.fail_on == "warning"
    with pytest.raises(ConfigError):
        Config().with_overrides({"unknown": 1})


def test_null_fail_on_is_rejected(tmp_path) -> None:
    path = write(tmp_path, "policy.json", json.dumps({"fail_on": None}))
    with pytest.raises(ConfigError):
        load_config(path)


def test_non_finite_numbers_are_rejected(tmp_path) -> None:
    path = write(tmp_path, "policy.json", '{"max_exemplar_age_s": NaN}')
    with pytest.raises(ConfigError):
        load_config(path)
