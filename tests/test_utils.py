"""Unit tests for file_warden.utils and file_warden.errors."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from file_warden.errors import FileWardenError, InvalidTargetError, PathNotFoundError
from file_warden.utils import (
    LOGGER_NAME,
    configure_logging,
    format_bytes,
    normalize_extension,
    parse_size,
    unique_destination,
    validate_directory,
)


def test_format_bytes() -> None:
    assert format_bytes(0) == "0 B"
    assert format_bytes(512) == "512 B"
    assert format_bytes(1024) == "1.00 KiB"
    assert format_bytes(1024 * 1024) == "1.00 MiB"
    with pytest.raises(ValueError, match="negative"):
        format_bytes(-1)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0", 0),
        ("512", 512),
        ("10B", 10),
        ("2K", 2048),
        ("2KB", 2000),
        ("1.5KiB", 1536),
        ("4M", 4 * 1024**2),
        ("3MB", 3 * 1000**2),
        ("1G", 1024**3),
    ],
)
def test_parse_size_valid(raw: str, expected: int) -> None:
    assert parse_size(raw) == expected


@pytest.mark.parametrize("raw", ["", "abc", "-5KB", "10XB"])
def test_parse_size_invalid(raw: str) -> None:
    with pytest.raises(ValueError, match="size"):
        parse_size(raw)


def test_validate_directory(tmp_path: Path) -> None:
    assert validate_directory(tmp_path) == tmp_path.resolve()

    missing = tmp_path / "does_not_exist"
    with pytest.raises(PathNotFoundError) as exc_info:
        validate_directory(missing)
    assert exc_info.value.exit_code == 2

    file_path = tmp_path / "file.txt"
    file_path.write_text("hi", encoding="utf-8")
    with pytest.raises(InvalidTargetError) as exc_info2:
        validate_directory(file_path)
    assert exc_info2.value.exit_code == 2


def test_unique_destination(tmp_path: Path) -> None:
    target = tmp_path / "report.pdf"
    assert unique_destination(target) == target

    target.write_text("1", encoding="utf-8")
    first_alt = tmp_path / "report (1).pdf"
    assert unique_destination(target) == first_alt

    first_alt.write_text("2", encoding="utf-8")
    assert unique_destination(target) == tmp_path / "report (2).pdf"


def test_normalize_extension() -> None:
    assert normalize_extension(Path("Archive.TAR.GZ")) == ".gz"
    assert normalize_extension(Path("Makefile")) == "<none>"


def test_configure_logging_levels() -> None:
    logger = configure_logging(verbose=True)
    assert logger.name == LOGGER_NAME
    assert logger.level == logging.DEBUG
    handler_count = len(logger.handlers)

    logger = configure_logging(quiet=True)
    assert logger.level == logging.ERROR
    assert len(logger.handlers) == handler_count

    logger = configure_logging()
    assert logger.level == logging.WARNING


def test_error_custom_exit_code() -> None:
    err = FileWardenError("boom", hint="try again", exit_code=9)
    assert err.exit_code == 9
    assert err.hint == "try again"
