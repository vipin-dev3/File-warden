"""Shared utility functions: logging setup, size formatting/parsing, and path helpers."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from file_warden.errors import InvalidTargetError, PathNotFoundError, PermissionDeniedError

LOGGER_NAME = "file_warden"

_SIZE_UNITS: dict[str, int] = {
    "B": 1,
    "K": 1024,
    "KB": 1000,
    "KIB": 1024,
    "M": 1024**2,
    "MB": 1000**2,
    "MIB": 1024**2,
    "G": 1024**3,
    "GB": 1000**3,
    "GIB": 1024**3,
    "T": 1024**4,
    "TB": 1000**4,
    "TIB": 1024**4,
}

_SIZE_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]*)\s*$")


def configure_logging(*, verbose: bool = False, quiet: bool = False) -> logging.Logger:
    """Configure the package root logger without attaching duplicate handlers."""
    logger = logging.getLogger(LOGGER_NAME)
    if verbose:
        level = logging.DEBUG
    elif quiet:
        level = logging.ERROR
    else:
        level = logging.WARNING

    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter("%(levelname)s [%(name)s] %(message)s")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    for existing_handler in logger.handlers:
        existing_handler.setLevel(level)
    logger.propagate = False
    return logger


def format_bytes(num_bytes: int) -> str:
    """Format a byte count into a human-readable string (binary IEC units)."""
    if num_bytes < 0:
        raise ValueError(f"Byte count cannot be negative: {num_bytes}")
    if num_bytes < 1024:
        return f"{num_bytes} B"
    value = float(num_bytes)
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB"):
        value /= 1024.0
        if value < 1024.0 or unit == "PiB":
            return f"{value:.2f} {unit}"
    return f"{num_bytes} B"  # pragma: no cover


def parse_size(raw: str) -> int:
    """Parse a size specification like ``'1024'``, ``'10KB'``, or ``'5MiB'`` into bytes."""
    match = _SIZE_PATTERN.match(raw)
    if not match:
        raise ValueError(f"Invalid size specification: {raw!r}")
    number_str, unit_raw = match.groups()
    unit = unit_raw.upper() or "B"
    multiplier = _SIZE_UNITS.get(unit)
    if multiplier is None:
        raise ValueError(f"Unknown size unit {unit_raw!r} in {raw!r}")
    return int(float(number_str) * multiplier)


def validate_directory(path: Path) -> Path:
    """Resolve and validate that ``path`` exists and is a directory."""
    resolved = path.expanduser()
    try:
        exists = resolved.exists()
        is_dir = resolved.is_dir() if exists else False
        resolved_dir = resolved.resolve() if exists and is_dir else resolved
    except PermissionError as exc:
        raise PermissionDeniedError(
            f"Permission denied accessing directory: {path}",
            hint="Check directory permissions or run with appropriate access.",
        ) from exc

    if not exists:
        raise PathNotFoundError(
            f"Directory does not exist: {path}",
            hint="Check the path spelling or create the directory first.",
        )
    if not is_dir:
        raise InvalidTargetError(
            f"Target path is not a directory: {path}",
            hint="Pass a directory path rather than a regular file.",
        )
    return resolved_dir


def unique_destination(dest: Path) -> Path:
    """Return a non-colliding path by appending `` (n)`` before the suffix if needed."""
    if not dest.exists() and not dest.is_symlink():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    parent = dest.parent
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
        counter += 1


def normalize_extension(path: Path) -> str:
    """Return lowercase file extension including leading dot, or ``'<none>'``."""
    suffix = path.suffix.lower()
    return suffix if suffix else "<none>"
