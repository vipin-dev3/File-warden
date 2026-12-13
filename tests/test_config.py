"""Unit tests for file_warden.config."""

from __future__ import annotations

from pathlib import Path

import pytest

from file_warden.config import (
    ENV_CONFIG_VAR,
    config_to_dict,
    default_config,
    default_config_path,
    init_config,
    load_config,
)
from file_warden.errors import ConfigError, ConfigValidationError
from file_warden.models import KeepStrategy, OrganizeBy


def test_default_config_and_init_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_CONFIG_VAR, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    expected_path = tmp_path / ".config" / "file-warden" / "config.toml"
    assert default_config_path() == expected_path

    # Missing default config falls back to built-in defaults
    loaded_default = load_config()
    assert loaded_default.source_path is None
    assert loaded_default == default_config()

    created = init_config()
    assert created == expected_path.resolve()
    assert created.exists()

    # Refuses overwrite without force
    with pytest.raises(ConfigError, match="already exists"):
        init_config()

    # Force overwrite succeeds
    init_config(force=True)

    loaded_file = load_config()
    assert loaded_file.source_path == created
    assert loaded_file.scan == loaded_default.scan
    assert loaded_file.dupes == loaded_default.dupes
    assert loaded_file.organize == loaded_default.organize

    as_dict = config_to_dict(loaded_file)
    assert as_dict["dupes"]["keep"] == "oldest"


def test_load_config_custom_values_and_env_var(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_path = tmp_path / "custom.toml"
    cfg_path.write_text(
        """
[scan]
top_n = 5
include_hidden = true
ignore_patterns = ["*.tmp"]

[dupes]
min_size = "2KiB"
keep = "newest"

[organize]
default_by = "date"
recursive = true

[organize.type_rules]
Notes = [".md", "txt"]

[[organize.custom_rules]]
name = "logs"
destination = "Logs"
extensions = [".log"]
patterns = ["*.log.*"]
""",
        encoding="utf-8",
    )
    monkeypatch.setenv(ENV_CONFIG_VAR, str(cfg_path))
    cfg = load_config()
    assert cfg.scan.top_n == 5
    assert cfg.scan.include_hidden is True
    assert cfg.scan.ignore_patterns == ("*.tmp",)
    assert cfg.dupes.min_size == 2048
    assert cfg.dupes.keep is KeepStrategy.NEWEST
    assert cfg.organize.default_by is OrganizeBy.DATE
    assert cfg.organize.recursive is True
    assert cfg.organize.type_rules == {"Notes": (".md", ".txt")}
    assert len(cfg.organize.custom_rules) == 1
    assert cfg.organize.custom_rules[0].destination == "Logs"


def test_load_config_explicit_missing_and_invalid_toml(tmp_path: Path) -> None:
    missing = tmp_path / "missing.toml"
    with pytest.raises(ConfigError, match="not found"):
        load_config(missing)

    dir_path = tmp_path / "adir"
    dir_path.mkdir()
    with pytest.raises(ConfigError, match="not a file"):
        load_config(dir_path)

    bad_toml = tmp_path / "bad.toml"
    bad_toml.write_text("[scan\nbad", encoding="utf-8")
    with pytest.raises(ConfigError, match="Invalid TOML"):
        load_config(bad_toml)


@pytest.mark.parametrize(
    ("toml_body", "expected_msg"),
    [
        ("[unknown]\nx = 1\n", "Unknown configuration"),
        ("[scan]\nbogus = 1\n", "scan.bogus"),
        ("[scan]\ntop_n = true\n", "non-negative integer"),
        ("[scan]\ninclude_hidden = 'yes'\n", "boolean"),
        ("[dupes]\nmin_size = 'badsize'\n", "dupes.min_size"),
        ("[dupes]\nkeep = 'random'\n", "dupes.keep"),
        ("[organize]\ndefault_by = 'magic'\n", "organize.default_by"),
        ("[organize.type_rules]\nEmpty = []\n", "at least one extension"),
        (
            "[[organize.custom_rules]]\n"
            "name = 'escape'\ndestination = '../out'\nextensions = ['.txt']\n",
            "safe relative path",
        ),
        (
            "[[organize.custom_rules]]\nname = 'empty'\ndestination = 'Out'\n",
            "at least one extension or glob pattern",
        ),
    ],
)
def test_config_validation_errors(tmp_path: Path, toml_body: str, expected_msg: str) -> None:
    cfg_path = tmp_path / "invalid.toml"
    cfg_path.write_text(toml_body, encoding="utf-8")
    with pytest.raises(ConfigValidationError, match=expected_msg):
        load_config(cfg_path)
