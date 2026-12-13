"""Additional edge-case tests for scanner, duplicates, organizer, config, and CLI."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from file_warden.cli import app
from file_warden.config import init_config, load_config
from file_warden.core.duplicates import find_duplicates, resolve_duplicates, select_keeper
from file_warden.core.organizer import UNDO_LOG_FILENAME, organize_directory, undo_organize
from file_warden.core.scanner import scan_directory
from file_warden.errors import (
    ConfigError,
    ConfigValidationError,
    HashingError,
    PermissionDeniedError,
)
from file_warden.models import OrganizeBy

runner = CliRunner()


def test_scanner_mocked_symlink_loop_and_entry_errors(tmp_path: Path) -> None:
    (tmp_path / "good.txt").write_text("ok", encoding="utf-8")
    fake_stat = tmp_path.stat()

    loop_entry = SimpleNamespace(
        name="loop_dir",
        path=str(tmp_path / "loop_dir"),
        is_symlink=lambda: True,
        is_dir=lambda follow_symlinks=False: True,
        is_file=lambda follow_symlinks=False: False,
        stat=lambda follow_symlinks=False: fake_stat,
    )
    broken_entry = SimpleNamespace(
        name="broken_link",
        path=str(tmp_path / "broken_link"),
        is_symlink=lambda: True,
        is_dir=lambda follow_symlinks=False: False,
        is_file=lambda follow_symlinks=False: False,
        stat=lambda follow_symlinks=False: (_ for _ in ()).throw(OSError("broken")),
    )
    unreadable_entry = SimpleNamespace(
        name="locked_file",
        path=str(tmp_path / "locked_file"),
        is_symlink=lambda: False,
        is_dir=lambda follow_symlinks=False: False,
        is_file=lambda follow_symlinks=False: True,
        stat=lambda follow_symlinks=False: (_ for _ in ()).throw(PermissionError("denied")),
    )

    class FakeScanCtx:
        def __enter__(self) -> list[object]:
            return [loop_entry, broken_entry, unreadable_entry]

        def __exit__(self, *args: object) -> None:
            return None

    with (
        patch("file_warden.core.scanner.os.scandir", return_value=FakeScanCtx()),
        patch("file_warden.core.scanner.os.stat", return_value=fake_stat),
    ):
        report = scan_directory(tmp_path, follow_symlinks=True)

    assert len(report.warnings) == 3
    assert any("loop" in w.reason.lower() for w in report.warnings)
    assert any("broken" in w.reason.lower() for w in report.warnings)
    assert any("permission" in w.reason.lower() for w in report.warnings)


def test_scanner_root_stat_permission_error(tmp_path: Path) -> None:
    with (
        patch.object(Path, "exists", side_effect=PermissionError("nope")),
        pytest.raises(PermissionDeniedError),
    ):
        scan_directory(tmp_path)

    with (
        patch("file_warden.core.scanner.validate_directory", return_value=tmp_path),
        patch("file_warden.core.scanner.os.stat", side_effect=PermissionError("nope")),
        pytest.raises(PermissionDeniedError),
    ):
        scan_directory(tmp_path)


def test_duplicates_edge_cases_and_io_failures(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="non-negative"):
        find_duplicates(tmp_path, min_size=-1)
    with pytest.raises(ValueError, match="at least one"):
        select_keeper(())

    f1 = tmp_path / "a.bin"
    f2 = tmp_path / "b.bin"
    f1.write_bytes(b"identical-data")
    f2.write_bytes(b"identical-data")

    # Partial hash failure recorded as warning
    with patch("file_warden.core.duplicates.partial_hash", side_effect=HashingError("io err")):
        res = find_duplicates(tmp_path)
    assert len(res.groups) == 0
    assert len(res.warnings) == 2

    # Full hash failure recorded as warning
    with patch("file_warden.core.duplicates.full_hash", side_effect=HashingError("io err")):
        res2 = find_duplicates(tmp_path)
    assert len(res2.groups) == 0
    assert len(res2.warnings) == 2

    # Delete/move failure captured in action errors
    os.utime(f1, (1000, 1000))
    os.utime(f2, (2000, 2000))
    scan = find_duplicates(tmp_path)
    with patch.object(Path, "unlink", side_effect=PermissionError("locked")):
        del_err = resolve_duplicates(scan.groups, delete=True, dry_run=False)
    assert len(del_err.errors) == 1
    assert "Delete failed" in del_err.errors[0].reason

    with patch("file_warden.core.duplicates.shutil.move", side_effect=OSError("disk full")):
        move_err = resolve_duplicates(scan.groups, move_to=tmp_path / "quarantine", dry_run=False)
    assert len(move_err.errors) == 1
    assert "Move failed" in move_err.errors[0].reason


def test_organizer_already_organized_and_partial_undo_missing_file(tmp_path: Path) -> None:
    docs = tmp_path / "Documents"
    docs.mkdir()
    (docs / "existing.pdf").write_bytes(b"pdf")
    (tmp_path / "new.pdf").write_bytes(b"pdf2")

    report = organize_directory(tmp_path, by=OrganizeBy.TYPE, recursive=True, dry_run=False)
    assert len(report.moves) == 1
    assert (docs / "new.pdf").exists()

    # Delete moved file externally before undo -> reported as error and undo log preserved
    (docs / "new.pdf").unlink()
    undo_res = undo_organize(tmp_path)
    assert len(undo_res.errors) == 1
    assert (tmp_path / UNDO_LOG_FILENAME).exists()


def test_config_extra_validation_cases(tmp_path: Path) -> None:
    bad_cases = [
        ("scan = 'not_a_table'\n", "must be a TOML table"),
        ("dupes = 42\n", "must be a TOML table"),
        ("organize = []\n", "must be a TOML table"),
        ("[dupes]\nkeep = 123\n", "must be a string"),
        ("[organize]\ndefault_by = 123\n", "must be a string"),
        ("[organize]\ntype_rules = 'bad'\n", "must be a TOML table"),
        ("[organize]\ncustom_rules = 'bad'\n", "array of tables"),
        (
            "[[organize.custom_rules]]\nname = ''\ndestination = 'Out'\nextensions = ['.txt']\n",
            "non-empty",
        ),
    ]
    for idx, (body, msg) in enumerate(bad_cases):
        p = tmp_path / f"bad_{idx}.toml"
        p.write_text(body, encoding="utf-8")
        with pytest.raises(ConfigValidationError, match=msg):
            load_config(p)

    with (
        patch.object(Path, "write_text", side_effect=PermissionError("ro")),
        pytest.raises(ConfigError, match="Failed to write"),
    ):
        init_config(tmp_path / "ro.toml")


def test_cli_additional_flows_and_module_entrypoint(tmp_path: Path) -> None:
    # Empty directory dupes & organize messages
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    assert "No duplicate files found" in runner.invoke(app, ["dupes", str(empty_dir)]).stdout
    assert "No files needed organizing" in runner.invoke(app, ["organize", str(empty_dir)]).stdout

    # Custom config with custom organize rules
    cfg = tmp_path / "cfg.toml"
    cfg.write_text(
        """
[[organize.custom_rules]]
name = "logs"
destination = "Logs"
extensions = [".log"]
""",
        encoding="utf-8",
    )
    work = tmp_path / "work"
    work.mkdir()
    (work / "server.log").write_text("line1", encoding="utf-8")
    (work / "dup1.bin").write_bytes(b"123456")
    (work / "dup2.bin").write_bytes(b"123456")

    custom_org = runner.invoke(
        app, ["--config", str(cfg), "organize", str(work), "--by", "custom", "--yes"]
    )
    assert custom_org.exit_code == 0
    assert (work / "Logs" / "server.log").exists()

    # Decline undo confirmation
    decline_undo = runner.invoke(app, ["organize", str(work), "--undo"], input="n\n")
    assert decline_undo.exit_code == 130

    # dupes --move-to --yes
    trash = tmp_path / "trash"
    move_res = runner.invoke(app, ["dupes", str(work), "--move-to", str(trash), "--yes"])
    assert move_res.exit_code == 0
    assert trash.exists()
    assert len(list(trash.iterdir())) == 1

    # Verify `python -m file_warden --version` works cleanly as a subprocess
    proc = subprocess.run(
        [sys.executable, "-m", "file_warden", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "file-warden" in proc.stdout
