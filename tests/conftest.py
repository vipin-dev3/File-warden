"""Shared pytest fixtures for file-warden unit and CLI tests."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def sample_tree(tmp_path: Path) -> Path:
    """Create a representative directory tree with files, subdirs, and duplicates."""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "notes.txt").write_text("hello world", encoding="utf-8")
    (root / "report.pdf").write_bytes(b"%PDF-1.4\n" + b"A" * 5000)
    sub = root / "sub"
    sub.mkdir()
    (sub / "copy.pdf").write_bytes(b"%PDF-1.4\n" + b"A" * 5000)
    (sub / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 1024)
    return root
