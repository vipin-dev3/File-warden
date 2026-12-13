"""Typed domain models and enums used across file-warden modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Protocol


class ProgressCallback(Protocol):
    """Protocol for reporting incremental progress from core operations."""

    def __call__(self, completed: int, total: int, description: str) -> None:
        """Report progress where ``total`` may be 0 if indeterminate."""


class KeepStrategy(str, Enum):
    """Policy selecting which file to retain in a duplicate group."""

    OLDEST = "oldest"
    NEWEST = "newest"
    SHORTEST = "shortest"


class OrganizeBy(str, Enum):
    """Supported file organization modes."""

    TYPE = "type"
    DATE = "date"
    EXT = "ext"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class FileEntry:
    """Metadata for a single scanned regular file."""

    path: Path
    size: int
    mtime: float
    extension: str


@dataclass(frozen=True, slots=True)
class ScanWarning:
    """Non-fatal issue encountered while traversing a directory."""

    path: Path
    reason: str


@dataclass(frozen=True, slots=True)
class ExtensionStat:
    """Aggregated file count and total size for a file extension."""

    extension: str
    count: int
    total_size: int


@dataclass(frozen=True, slots=True)
class ScanReport:
    """Complete result of scanning a directory tree."""

    root: Path
    total_files: int
    total_dirs: int
    total_size: int
    symlink_count: int
    largest_files: tuple[FileEntry, ...]
    extension_stats: tuple[ExtensionStat, ...]
    warnings: tuple[ScanWarning, ...]
    duration_seconds: float


@dataclass(frozen=True, slots=True)
class DuplicateGroup:
    """A set of files sharing identical size and full SHA-256 content."""

    digest: str
    file_size: int
    files: tuple[FileEntry, ...]

    @property
    def wasted_bytes(self) -> int:
        """Total bytes reclaimable by keeping one copy."""
        return max(0, len(self.files) - 1) * self.file_size


@dataclass(frozen=True, slots=True)
class DuplicateScanResult:
    """Summary and groups returned by the 3-stage duplicate detector."""

    root: Path
    min_size: int
    files_scanned: int
    size_candidates: int
    partial_hash_candidates: int
    groups: tuple[DuplicateGroup, ...]
    warnings: tuple[ScanWarning, ...]
    duration_seconds: float

    @property
    def total_duplicate_files(self) -> int:
        """Count of redundant files (excluding one retained file per group)."""
        return sum(max(0, len(group.files) - 1) for group in self.groups)

    @property
    def total_wasted_bytes(self) -> int:
        """Total reclaimable bytes across all duplicate groups."""
        return sum(group.wasted_bytes for group in self.groups)


@dataclass(frozen=True, slots=True)
class DuplicateActionItem:
    """Planned or executed action on a single duplicate file."""

    kept: Path
    target: Path
    destination: Path | None
    size: int
    action: str
    executed: bool


@dataclass(frozen=True, slots=True)
class DuplicateActionReport:
    """Result of deleting or moving duplicate files."""

    items: tuple[DuplicateActionItem, ...]
    errors: tuple[ScanWarning, ...]
    dry_run: bool

    @property
    def reclaimed_bytes(self) -> int:
        """Bytes deleted or moved."""
        return sum(item.size for item in self.items)


@dataclass(frozen=True, slots=True)
class CustomRule:
    """User-defined organize rule matching file extensions or glob patterns."""

    name: str
    destination: str
    extensions: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PlannedMove:
    """A single file move planned or executed during organize."""

    source: Path
    destination: Path
    category: str
    size: int


@dataclass(frozen=True, slots=True)
class OrganizeReport:
    """Summary of an organize run (or dry-run)."""

    root: Path
    mode: OrganizeBy
    moves: tuple[PlannedMove, ...]
    skipped: tuple[ScanWarning, ...]
    dry_run: bool
    undo_log_path: Path | None
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass(frozen=True, slots=True)
class UndoReport:
    """Summary of reversing a previous organize operation."""

    root: Path
    undo_log_path: Path
    restored: tuple[PlannedMove, ...]
    removed_dirs: tuple[Path, ...]
    errors: tuple[ScanWarning, ...]
    dry_run: bool
