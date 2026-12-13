"""Unit tests for file_warden.core.hasher."""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import patch

import pytest

from file_warden.core.hasher import full_hash, partial_hash
from file_warden.errors import HashingError


def test_partial_and_full_hash_small_file(tmp_path: Path) -> None:
    file_path = tmp_path / "small.bin"
    data = b"small payload"
    file_path.write_bytes(data)

    expected_full = hashlib.sha256(data).hexdigest()
    assert full_hash(file_path) == expected_full
    # Partial hash differs from full hash because it prefixes 8-byte size header
    assert len(partial_hash(file_path)) == 64


def test_partial_hash_distinguishes_middle_vs_head_tail(tmp_path: Path) -> None:
    a = tmp_path / "a.bin"
    b = tmp_path / "b.bin"
    c = tmp_path / "c.bin"

    head = b"H" * 64
    tail = b"T" * 64
    a.write_bytes(head + b"1" * 1000 + tail)
    b.write_bytes(head + b"2" * 1000 + tail)
    c.write_bytes(head + b"1" * 1000 + b"X" * 64)

    # Same size, head, and tail -> identical partial_hash, distinct full_hash
    assert partial_hash(a, sample_size=64) == partial_hash(b, sample_size=64)
    assert full_hash(a) != full_hash(b)
    # Different tail -> distinct partial_hash
    assert partial_hash(a, sample_size=64) != partial_hash(c, sample_size=64)


def test_hasher_validation_and_missing_file(tmp_path: Path) -> None:
    missing = tmp_path / "nope.bin"
    with pytest.raises(HashingError):
        partial_hash(missing)
    with pytest.raises(HashingError):
        full_hash(missing)
    with pytest.raises(ValueError, match="sample_size"):
        partial_hash(missing, sample_size=0)
    with pytest.raises(ValueError, match="chunk_size"):
        partial_hash(missing, chunk_size=0)
    with pytest.raises(ValueError, match="chunk_size"):
        full_hash(missing, chunk_size=0)


def test_hasher_permission_error(tmp_path: Path) -> None:
    target = tmp_path / "secret.bin"
    target.write_bytes(b"1234")
    with (
        patch.object(Path, "open", side_effect=PermissionError("locked")),
        pytest.raises(HashingError),
    ):
        full_hash(target)
