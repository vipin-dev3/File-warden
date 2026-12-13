"""Directory scanning engine with symlink-loop protection and summary stats."""

from __future__ import annotations

import fnmatch
import heapq
import logging
import os
import time
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from file_warden.errors import PermissionDeniedError
from file_warden.models import (
    ExtensionStat,
    FileEntry,
    ProgressCallback,
    ScanReport,
    ScanWarning,
)
from file_warden.utils import LOGGER_NAME, normalize_extension, validate_directory

logger = logging.getLogger(f"{LOGGER_NAME}.scanner")

DEFAULT_IGNORE_PATTERNS: tuple[str, ...] = (
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    "node_modules",
    ".venv",
    ".file-warden-undo.json",
)


def _matches_any(name: str, patterns: Sequence[str]) -> bool:
    return any(fnmatch.fnmatch(name, pattern) for pattern in patterns)


def _dir_identity(path: Path, stat_result: os.stat_result | None = None) -> tuple[int, int] | Path:
    resolved = path.resolve()
    if stat_result is not None and stat_result.st_ino != 0:
        return (stat_result.st_dev, stat_result.st_ino)
    return resolved


def collect_files(
    root: Path,
    *,
    recursive: bool = True,
    include_hidden: bool = False,
    follow_symlinks: bool = False,
    ignore_patterns: Sequence[str] = DEFAULT_IGNORE_PATTERNS,
    progress: ProgressCallback | None = None,
) -> tuple[list[FileEntry], list[ScanWarning], int, int]:
    """Safely traverse ``root`` and collect regular files, warnings, dir count, and symlinks."""
    resolved_root = validate_directory(root)
    files: list[FileEntry] = []
    warnings: list[ScanWarning] = []
    total_dirs = 0
    symlink_count = 0

    try:
        root_stat = os.stat(resolved_root)
    except PermissionError as exc:
        raise PermissionDeniedError(
            f"Permission denied accessing directory: {resolved_root}",
            hint="Check directory permissions or run with appropriate access.",
        ) from exc
    except OSError as exc:
        raise PermissionDeniedError(f"Cannot access directory {resolved_root}: {exc}") from exc

    visited_dirs: set[tuple[int, int] | Path] = {
        _dir_identity(resolved_root, root_stat),
        resolved_root,
    }
    stack: list[Path] = [resolved_root]

    while stack:
        current_dir = stack.pop()
        try:
            with os.scandir(current_dir) as entries:
                entry_list = list(entries)
        except PermissionError as exc:
            if current_dir == resolved_root:
                raise PermissionDeniedError(
                    f"Permission denied listing directory: {resolved_root}",
                    hint="Check directory permissions.",
                ) from exc
            logger.warning("Permission denied scanning %s: %s", current_dir, exc)
            warnings.append(ScanWarning(path=current_dir, reason=f"Permission denied: {exc}"))
            continue
        except OSError as exc:
            if current_dir == resolved_root:
                raise PermissionDeniedError(
                    f"Failed listing directory {resolved_root}: {exc}"
                ) from exc
            logger.warning("OS error scanning %s: %s", current_dir, exc)
            warnings.append(ScanWarning(path=current_dir, reason=f"Cannot read directory: {exc}"))
            continue

        for entry in entry_list:
            name = entry.name
            entry_path = Path(entry.path)

            if _matches_any(name, ignore_patterns):
                logger.debug("Ignoring %s by pattern", entry_path)
                continue

            if not include_hidden and name.startswith("."):
                logger.debug("Skipping hidden entry %s", entry_path)
                continue

            try:
                is_symlink = entry.is_symlink()
            except OSError as exc:
                warnings.append(ScanWarning(path=entry_path, reason=f"Stat error: {exc}"))
                continue

            if is_symlink:
                symlink_count += 1
                if not follow_symlinks:
                    logger.debug("Skipping symlink %s", entry_path)
                    continue
                try:
                    entry.stat(follow_symlinks=True)
                except OSError as exc:
                    warnings.append(
                        ScanWarning(path=entry_path, reason=f"Broken or unreadable symlink: {exc}")
                    )
                    continue

            try:
                if entry.is_dir(follow_symlinks=follow_symlinks):
                    if not recursive:
                        continue
                    dir_stat = (
                        os.stat(entry_path)
                        if (follow_symlinks and is_symlink)
                        else entry.stat(follow_symlinks=follow_symlinks)
                    )
                    resolved_dir = entry_path.resolve()
                    ident = _dir_identity(resolved_dir, dir_stat)
                    if ident in visited_dirs or resolved_dir in visited_dirs:
                        logger.warning("Symlink loop detected at %s", entry_path)
                        warnings.append(
                            ScanWarning(path=entry_path, reason="Symlink loop detected; skipped")
                        )
                        continue
                    visited_dirs.add(ident)
                    visited_dirs.add(resolved_dir)
                    total_dirs += 1
                    stack.append(entry_path)
                elif entry.is_file(follow_symlinks=follow_symlinks):
                    file_stat = entry.stat(follow_symlinks=follow_symlinks)
                    files.append(
                        FileEntry(
                            path=entry_path,
                            size=file_stat.st_size,
                            mtime=file_stat.st_mtime,
                            extension=normalize_extension(entry_path),
                        )
                    )
                    if progress is not None:
                        progress(len(files), 0, f"Scanning {entry_path.name}")
            except PermissionError as exc:
                warnings.append(ScanWarning(path=entry_path, reason=f"Permission denied: {exc}"))
            except OSError as exc:
                warnings.append(ScanWarning(path=entry_path, reason=f"Unreadable entry: {exc}"))

    return files, warnings, total_dirs, symlink_count


def scan_directory(
    root: Path,
    *,
    top_n: int = 10,
    include_hidden: bool = False,
    follow_symlinks: bool = False,
    ignore_patterns: Sequence[str] = DEFAULT_IGNORE_PATTERNS,
    progress: ProgressCallback | None = None,
) -> ScanReport:
    """Scan ``root`` recursively and return file statistics and largest files."""
    if top_n < 0:
        raise ValueError("top_n must be non-negative")

    start = time.perf_counter()
    files, warnings, total_dirs, symlink_count = collect_files(
        root,
        recursive=True,
        include_hidden=include_hidden,
        follow_symlinks=follow_symlinks,
        ignore_patterns=ignore_patterns,
        progress=progress,
    )

    total_size = 0
    ext_counts: dict[str, int] = defaultdict(int)
    ext_sizes: dict[str, int] = defaultdict(int)

    for entry in files:
        total_size += entry.size
        ext_counts[entry.extension] += 1
        ext_sizes[entry.extension] += entry.size

    largest = (
        tuple(heapq.nlargest(top_n, files, key=lambda item: (item.size, str(item.path))))
        if top_n > 0
        else ()
    )
    ext_stats = tuple(
        sorted(
            (
                ExtensionStat(extension=ext, count=count, total_size=ext_sizes[ext])
                for ext, count in ext_counts.items()
            ),
            key=lambda item: (-item.total_size, -item.count, item.extension),
        )
    )
    elapsed = time.perf_counter() - start
    resolved_root = validate_directory(root)
    logger.info(
        "Scanned %s: %d files (%d bytes) across %d dirs in %.3fs",
        resolved_root,
        len(files),
        total_size,
        total_dirs,
        elapsed,
    )
    return ScanReport(
        root=resolved_root,
        total_files=len(files),
        total_dirs=total_dirs,
        total_size=total_size,
        symlink_count=symlink_count,
        largest_files=largest,
        extension_stats=ext_stats,
        warnings=tuple(warnings),
        duration_seconds=elapsed,
    )
