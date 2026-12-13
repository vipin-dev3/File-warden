"""Unit tests for file_warden.core.organizer."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import pytest

from file_warden.core.organizer import UNDO_LOG_FILENAME, organize_directory, undo_organize
from file_warden.errors import UndoError
from file_warden.models import CustomRule, OrganizeBy


def test_organize_by_type_dry_run_execute_and_undo(tmp_path: Path) -> None:
    (tmp_path / "doc.pdf").write_bytes(b"pdf")
    (tmp_path / "pic.png").write_bytes(b"png")
    (tmp_path / "script.py").write_text("print(1)", encoding="utf-8")
    (tmp_path / "mystery.xyz").write_text("?", encoding="utf-8")
    # Existing nested file stays untouched when recursive=False
    nested = tmp_path / "existing_dir"
    nested.mkdir()
    (nested / "keep_here.txt").write_text("stay", encoding="utf-8")

    dry = organize_directory(tmp_path, by=OrganizeBy.TYPE, dry_run=True)
    assert dry.dry_run is True
    assert len(dry.moves) == 4
    assert dry.undo_log_path is None
    assert (tmp_path / "doc.pdf").exists()

    report = organize_directory(tmp_path, by=OrganizeBy.TYPE, dry_run=False)
    assert report.dry_run is False
    assert report.undo_log_path == tmp_path.resolve() / UNDO_LOG_FILENAME
    assert (tmp_path / "Documents" / "doc.pdf").exists()
    assert (tmp_path / "Images" / "pic.png").exists()
    assert (tmp_path / "Code" / "script.py").exists()
    assert (tmp_path / "Other" / "mystery.xyz").exists()
    assert (nested / "keep_here.txt").exists()

    undo_report = undo_organize(tmp_path)
    assert len(undo_report.restored) == 4
    assert not undo_report.errors
    assert (tmp_path / "doc.pdf").exists()
    assert (tmp_path / "pic.png").exists()
    assert not (tmp_path / "Documents").exists()
    assert not (tmp_path / UNDO_LOG_FILENAME).exists()


def test_organize_by_date_and_ext_and_collisions(tmp_path: Path) -> None:
    f1 = tmp_path / "alpha.txt"
    f1.write_text("one", encoding="utf-8")
    ts = datetime(2024, 5, 15, 12, 0, 0).timestamp()
    os.utime(f1, (ts, ts))

    f2 = tmp_path / "README"
    f2.write_text("readme", encoding="utf-8")

    # Organize by date
    date_report = organize_directory(tmp_path, by=OrganizeBy.DATE, dry_run=False)
    assert len(date_report.moves) == 2
    assert (tmp_path / "2024" / "05" / "alpha.txt").exists()
    undo_organize(tmp_path)

    # Organize by extension
    ext_report = organize_directory(tmp_path, by=OrganizeBy.EXT, dry_run=False)
    assert len(ext_report.moves) == 2
    assert (tmp_path / "txt" / "alpha.txt").exists()
    assert (tmp_path / "no_extension" / "README").exists()

    # Re-running organize handles collision safely when recursive=True or new file added
    (tmp_path / "alpha.txt").write_text("two", encoding="utf-8")
    collision_report = organize_directory(tmp_path, by=OrganizeBy.EXT, dry_run=False)
    assert len(collision_report.moves) == 1
    assert (tmp_path / "txt" / "alpha (1).txt").exists()


def test_organize_custom_rules_and_recursive(tmp_path: Path) -> None:
    sub = tmp_path / "sub"
    sub.mkdir()
    (tmp_path / "app.log").write_text("log1", encoding="utf-8")
    (sub / "app.log").write_text("log2", encoding="utf-8")
    (tmp_path / "invoice_2025.pdf").write_bytes(b"pdf")
    (tmp_path / "ignored.tmp").write_text("x", encoding="utf-8")

    rules = (
        CustomRule(name="logs", destination="Logs", extensions=(".log",)),
        CustomRule(name="invoices", destination="Finance/Invoices", patterns=("invoice_*",)),
    )
    report = organize_directory(
        tmp_path,
        by=OrganizeBy.CUSTOM,
        recursive=True,
        custom_rules=rules,
        dry_run=False,
    )
    assert len(report.moves) == 3
    assert (tmp_path / "Logs" / "app.log").exists()
    assert (tmp_path / "Logs" / "app (1).log").exists()
    assert (tmp_path / "Finance" / "Invoices" / "invoice_2025.pdf").exists()
    assert (tmp_path / "ignored.tmp").exists()
    assert any("No custom rule matched" in item.reason for item in report.skipped)


def test_undo_errors(tmp_path: Path) -> None:
    with pytest.raises(UndoError, match="No undo log"):
        undo_organize(tmp_path)

    undo_file = tmp_path / UNDO_LOG_FILENAME
    undo_file.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(UndoError, match="Failed to read"):
        undo_organize(tmp_path)

    undo_file.write_text(json.dumps({"moves": "bad"}), encoding="utf-8")
    with pytest.raises(UndoError, match="Invalid undo log"):
        undo_organize(tmp_path)

    # Path escape protection
    undo_file.write_text(
        json.dumps(
            {
                "moves": [
                    {
                        "source": str(tmp_path.parent / "escape.txt"),
                        "destination": str(tmp_path / "a.txt"),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(UndoError, match="escapes"):
        undo_organize(tmp_path)
