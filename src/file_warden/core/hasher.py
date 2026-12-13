"""Streaming partial and full SHA-256 file hashing utilities."""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

from file_warden.errors import HashingError
from file_warden.utils import LOGGER_NAME

logger = logging.getLogger(f"{LOGGER_NAME}.hasher")

DEFAULT_SAMPLE_SIZE = 4096
DEFAULT_CHUNK_SIZE = 65536


def partial_hash(
    path: Path,
    *,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> str:
    """Compute a fast SHA-256 fingerprint using file size, head, and tail bytes."""
    if sample_size <= 0:
        raise ValueError("sample_size must be positive")
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")

    hasher = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            hasher.update(size.to_bytes(8, byteorder="big", signed=False))
            if size <= sample_size * 2:
                while chunk := handle.read(chunk_size):
                    hasher.update(chunk)
            else:
                remaining = sample_size
                while remaining > 0:
                    chunk = handle.read(min(chunk_size, remaining))
                    if not chunk:
                        break
                    hasher.update(chunk)
                    remaining -= len(chunk)

                handle.seek(size - sample_size, os.SEEK_SET)
                remaining = sample_size
                while remaining > 0:
                    chunk = handle.read(min(chunk_size, remaining))
                    if not chunk:
                        break
                    hasher.update(chunk)
                    remaining -= len(chunk)
    except OSError as exc:
        logger.debug("Partial hash failed for %s: %s", path, exc)
        raise HashingError(f"Failed to read file for partial hashing ({path}): {exc}") from exc

    return hasher.hexdigest()


def full_hash(path: Path, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> str:
    """Compute the full SHA-256 hex digest of ``path`` using bounded memory."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")

    hasher = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(chunk_size):
                hasher.update(chunk)
    except OSError as exc:
        logger.debug("Full hash failed for %s: %s", path, exc)
        raise HashingError(f"Failed to read file for full hashing ({path}): {exc}") from exc

    return hasher.hexdigest()
