"""Unit tests for file_warden.core.scanner."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from file_warden.core.scanner import scan_directory
from file_warden.errors import PathNotFoundError, PermissionDeniedError


def test_scan_directory_basic(sample_tree: Path) -> None:
    report = scan_directory(sample_tree, top_n=2)

    assert report.root == sample_tree.resolve()
    assert report.total_files == 4
    assert report.total_dirs == 1
    assert report.total_size == len("hello world") + 2 * (9 + 5000) + (8 + 1024)
    assert len(report.largest_files) == 2
    assert report.largest_files[0].size == 5009
    assert report.largest_files[1].size == 5009
    assert report.extension_stats[0].extension == ".pdf"
    assert report.extension_stats[0].count == 2


def test_scan_directory_hidden_and_ignores(tmp_path: Path) -> None:
    (tmp_path / "visible.txt").write_text("ok", encoding="utf-8")
    (tmp_path / ".secret").write_text("hidden", encoding="utf-8")
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "config").write_text("repo", encoding="utf-8")

    default_report = scan_directory(tmp_path)
    assert default_report.total_files == 1

    hidden_report = scan_directory(tmp_path, include_hidden=True)
    # .git is still ignored by DEFAULT_IGNORE_PATTERNS, .secret is included
    assert hidden_report.total_files == 2


def test_scan_directory_progress_callback(sample_tree: Path) -> None:
    calls: list[tuple[int, int, str]] = []
    scan_directory(
        sample_tree,
        progress=lambda done, total, desc: calls.append((done, total, desc)),
    )
    assert len(calls) == 4
    assert calls[-1][0] == 4


def test_scan_directory_missing_and_invalid(tmp_path: Path) -> None:
    with pytest.raises(PathNotFoundError):
        scan_directory(tmp_path / "missing")
    with pytest.raises(ValueError, match="non-negative"):
        scan_directory(tmp_path, top_n=-1)


def test_scan_directory_root_permission_error(tmp_path: Path) -> None:
    with (
        patch("file_warden.core.scanner.os.scandir", side_effect=PermissionError("denied")),
        pytest.raises(PermissionDeniedError),
    ):
        scan_directory(tmp_path)


def test_scan_directory_subdir_permission_warning(tmp_path: Path) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    (tmp_path / "ok.txt").write_text("fine", encoding="utf-8")

    real_scandir = os.scandir

    def fake_scandir(path: Path | str) -> object:
        if Path(path) == locked:
            raise PermissionError("locked")
        return real_scandir(path)

    with patch("file_warden.core.scanner.os.scandir", side_effect=fake_scandir):
        report = scan_directory(tmp_path)

    assert report.total_files == 1
    assert len(report.warnings) == 1
    assert report.warnings[0].path == locked


def test_scan_directory_symlink_loop_and_broken_symlink(tmp_path: Path) -> None:
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    (real_dir / "a.txt").write_text("hello", encoding="utf-8")
    loop_link = real_dir / "loop"
    broken_link = tmp_path / "broken"

    try:
        loop_link.symlink_to(real_dir, target_is_directory=True)
        broken_link.symlink_to(tmp_path / "nonexistent")
    except OSError:
        pytest.skip("OS does not allow creating symlinks in this environment")

    no_follow = scan_directory(tmp_path, follow_symlinks=False)
    assert no_follow.total_files == 1
    assert no_follow.symlink_count == 2

    follow = scan_directory(tmp_path, follow_symlinks=True)
    assert follow.total_files == 1
    assert any("loop" in w.reason.lower() for w in follow.warnings)
    assert any("broken" in w.reason.lower() for w in follow.warnings)
