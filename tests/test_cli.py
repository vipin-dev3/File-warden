"""CLI integration tests using Typer's CliRunner."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_warden import __version__
from file_warden.cli import app
from file_warden.config import ENV_CONFIG_VAR

runner = CliRunner()


def test_version_and_help() -> None:
    res = runner.invoke(app, ["--version"])
    assert res.exit_code == 0
    assert __version__ in res.stdout

    help_res = runner.invoke(app, ["--help"])
    assert help_res.exit_code == 0
    assert "scan" in help_res.stdout
    assert "dupes" in help_res.stdout
    assert "organize" in help_res.stdout
    assert "config" in help_res.stdout


def test_global_conflicting_flags() -> None:
    res = runner.invoke(app, ["--verbose", "--quiet", "config", "show"])
    assert res.exit_code == 2
    assert "cannot be used together" in res.output


def test_scan_command_and_errors(sample_tree: Path, tmp_path: Path) -> None:
    res = runner.invoke(app, ["scan", str(sample_tree), "--top", "2"])
    assert res.exit_code == 0
    assert "Scan Summary" in res.stdout
    assert "report.pdf" in res.stdout

    quiet_res = runner.invoke(app, ["--quiet", "scan", str(sample_tree)])
    assert quiet_res.exit_code == 0
    assert quiet_res.stdout == ""

    missing = tmp_path / "nope"
    err_res = runner.invoke(app, ["scan", str(missing)])
    assert err_res.exit_code == 2
    assert "does not exist" in err_res.output


def test_dupes_command_dry_run_prompt_and_delete(tmp_path: Path) -> None:
    a = tmp_path / "a.bin"
    b = tmp_path / "b.bin"
    a.write_bytes(b"same-bytes-12345")
    b.write_bytes(b"same-bytes-12345")
    os.utime(a, (1000, 1000))
    os.utime(b, (2000, 2000))

    # Read-only report
    report_res = runner.invoke(app, ["dupes", str(tmp_path)])
    assert report_res.exit_code == 0
    assert "Duplicate Groups" in report_res.stdout

    # Dry-run delete leaves both intact
    dry_res = runner.invoke(app, ["dupes", str(tmp_path), "--delete", "--dry-run"])
    assert dry_res.exit_code == 0
    assert "Dry Run" in dry_res.stdout
    assert a.exists()
    assert b.exists()

    # Confirmation declined exits cleanly with 130
    abort_res = runner.invoke(app, ["dupes", str(tmp_path), "--delete"], input="n\n")
    assert abort_res.exit_code == 130
    assert b.exists()

    # --yes deletes redundant copy
    del_res = runner.invoke(app, ["dupes", str(tmp_path), "--delete", "--yes"])
    assert del_res.exit_code == 0
    assert a.exists()
    assert not b.exists()


def test_dupes_mutually_exclusive_flags(tmp_path: Path) -> None:
    res = runner.invoke(
        app, ["dupes", str(tmp_path), "--delete", "--move-to", str(tmp_path / "trash")]
    )
    assert res.exit_code == 2


def test_organize_and_undo_commands(tmp_path: Path) -> None:
    (tmp_path / "doc.pdf").write_bytes(b"%PDF")
    (tmp_path / "pic.jpg").write_bytes(b"jpg")

    dry_res = runner.invoke(app, ["organize", str(tmp_path), "--by", "type", "--dry-run"])
    assert dry_res.exit_code == 0
    assert "Dry Run" in dry_res.stdout
    assert (tmp_path / "doc.pdf").exists()

    # Decline prompt
    decline_res = runner.invoke(app, ["organize", str(tmp_path), "--by", "type"], input="n\n")
    assert decline_res.exit_code == 130

    # Execute organize with --yes
    org_res = runner.invoke(app, ["organize", str(tmp_path), "--by", "type", "--yes"])
    assert org_res.exit_code == 0
    assert (tmp_path / "Documents" / "doc.pdf").exists()
    assert (tmp_path / "Images" / "pic.jpg").exists()

    # Undo dry run
    undo_dry = runner.invoke(app, ["organize", str(tmp_path), "--undo", "--dry-run"])
    assert undo_dry.exit_code == 0
    assert "Undo Preview" in undo_dry.stdout
    assert (tmp_path / "Documents" / "doc.pdf").exists()

    # Execute undo
    undo_res = runner.invoke(app, ["organize", str(tmp_path), "--undo", "--yes"])
    assert undo_res.exit_code == 0
    assert (tmp_path / "doc.pdf").exists()
    assert (tmp_path / "pic.jpg").exists()

    # Second undo errors cleanly with exit code 5
    no_undo = runner.invoke(app, ["organize", str(tmp_path), "--undo"])
    assert no_undo.exit_code == 5


def test_organize_custom_without_rules_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(ENV_CONFIG_VAR, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / "file.txt").write_text("hi", encoding="utf-8")

    res = runner.invoke(app, ["organize", str(tmp_path), "--by", "custom"])
    assert res.exit_code == 4
    assert "No custom rules" in res.output


def test_config_init_and_show_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_CONFIG_VAR, raising=False)
    cfg_path = tmp_path / "myconfig.toml"

    show_default = runner.invoke(app, ["config", "show"])
    assert show_default.exit_code == 0
    assert "Effective Configuration" in show_default.stdout

    init_res = runner.invoke(app, ["--config", str(cfg_path), "config", "init"])
    assert init_res.exit_code == 0
    assert cfg_path.exists()

    init_again = runner.invoke(app, ["--config", str(cfg_path), "config", "init"])
    assert init_again.exit_code == 4

    init_force = runner.invoke(app, ["--config", str(cfg_path), "config", "init", "--force"])
    assert init_force.exit_code == 0

    show_custom = runner.invoke(app, ["--config", str(cfg_path), "config", "show"])
    assert show_custom.exit_code == 0
    collapsed = show_custom.stdout.replace("\n", "")
    assert str(cfg_path.resolve()) in collapsed
