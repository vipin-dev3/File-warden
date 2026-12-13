"""Unit tests for file_warden.core.duplicates."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from file_warden.core.duplicates import find_duplicates, resolve_duplicates, select_keeper
from file_warden.errors import FileWardenError, InvalidTargetError
from file_warden.models import FileEntry, KeepStrategy


def test_find_duplicates_three_stage_pipeline(tmp_path: Path) -> None:
    # Exact duplicates
    (tmp_path / "dup1.bin").write_bytes(b"HEAD" + b"A" * 200 + b"TAIL")
    (tmp_path / "dup2.bin").write_bytes(b"HEAD" + b"A" * 200 + b"TAIL")
    # Partial-hash collision (same size, head, tail; different middle)
    (tmp_path / "near.bin").write_bytes(b"HEAD" + b"B" * 200 + b"TAIL")
    # Unique size
    (tmp_path / "unique.bin").write_bytes(b"UNIQUE")
    # Empty file (excluded by default min_size=1)
    (tmp_path / "empty1.bin").write_bytes(b"")
    (tmp_path / "empty2.bin").write_bytes(b"")

    result = find_duplicates(tmp_path, sample_size=4)
    assert result.files_scanned == 4
    assert result.size_candidates == 3
    assert result.partial_hash_candidates == 3
    assert len(result.groups) == 1
    assert len(result.groups[0].files) == 2
    assert result.total_duplicate_files == 1
    assert result.total_wasted_bytes == 208


def test_find_duplicates_min_size_zero_includes_empty(tmp_path: Path) -> None:
    (tmp_path / "e1.txt").write_bytes(b"")
    (tmp_path / "e2.txt").write_bytes(b"")

    result = find_duplicates(tmp_path, min_size=0)
    assert len(result.groups) == 1
    assert result.groups[0].file_size == 0


def test_select_keeper_strategies(tmp_path: Path) -> None:
    older = FileEntry(
        path=tmp_path / "very_long_older_name.txt",
        size=10,
        mtime=100.0,
        extension=".txt",
    )
    newer = FileEntry(path=tmp_path / "b.txt", size=10, mtime=200.0, extension=".txt")
    middle = FileEntry(path=tmp_path / "a.txt", size=10, mtime=150.0, extension=".txt")

    kept, rest = select_keeper([newer, older, middle], KeepStrategy.OLDEST)
    assert kept == older
    assert len(rest) == 2

    kept_new, _ = select_keeper([newer, older, middle], KeepStrategy.NEWEST)
    assert kept_new == newer

    kept_short, _ = select_keeper([newer, older, middle], KeepStrategy.SHORTEST)
    assert kept_short == middle


def test_resolve_duplicates_dry_run_move_and_delete(tmp_path: Path) -> None:
    f1 = tmp_path / "orig.txt"
    f2 = tmp_path / "sub" / "orig.txt"
    f3 = tmp_path / "sub2" / "orig.txt"
    f2.parent.mkdir()
    f3.parent.mkdir()
    payload = b"duplicate content payload"
    for p in (f1, f2, f3):
        p.write_bytes(payload)
    os.utime(f1, (1000, 1000))
    os.utime(f2, (2000, 2000))
    os.utime(f3, (3000, 3000))

    scan = find_duplicates(tmp_path)
    quarantine = tmp_path / "quarantine"

    # Dry-run move should not touch files or create quarantine dir
    dry_report = resolve_duplicates(scan.groups, move_to=quarantine, dry_run=True)
    assert dry_report.dry_run is True
    assert len(dry_report.items) == 2
    assert not quarantine.exists()
    assert f1.exists()
    assert f2.exists()
    assert f3.exists()

    # Real move handles filename collisions cleanly
    move_report = resolve_duplicates(scan.groups, move_to=quarantine, dry_run=False)
    assert len(move_report.items) == 2
    assert f1.exists()
    assert not f2.exists()
    assert not f3.exists()
    assert len(list(quarantine.iterdir())) == 2

    # Move back or test delete on new duplicates
    (tmp_path / "d1.txt").write_bytes(b"abc123")
    (tmp_path / "d2.txt").write_bytes(b"abc123")
    os.utime(tmp_path / "d1.txt", (1000, 1000))
    os.utime(tmp_path / "d2.txt", (2000, 2000))
    scan2 = find_duplicates(tmp_path)
    del_report = resolve_duplicates(scan2.groups, delete=True, dry_run=False)
    assert any(item.target == tmp_path / "d2.txt" and item.executed for item in del_report.items)
    assert (tmp_path / "d1.txt").exists()
    assert not (tmp_path / "d2.txt").exists()


def test_resolve_duplicates_invalid_arguments(tmp_path: Path) -> None:
    with pytest.raises(FileWardenError):
        resolve_duplicates((), delete=True, move_to=tmp_path)
    with pytest.raises(FileWardenError):
        resolve_duplicates((), delete=False, move_to=None)

    file_target = tmp_path / "not_a_dir.txt"
    file_target.write_text("x", encoding="utf-8")
    with pytest.raises(InvalidTargetError):
        resolve_duplicates((), move_to=file_target, dry_run=True)
