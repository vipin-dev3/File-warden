"""Three-stage duplicate file detection and safe deletion/move resolution."""

from __future__ import annotations

import logging
import shutil
import time
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from file_warden.core.hasher import DEFAULT_CHUNK_SIZE, DEFAULT_SAMPLE_SIZE, full_hash, partial_hash
from file_warden.core.scanner import DEFAULT_IGNORE_PATTERNS, collect_files
from file_warden.errors import FileWardenError, HashingError, InvalidTargetError
from file_warden.models import (
    DuplicateActionItem,
    DuplicateActionReport,
    DuplicateGroup,
    DuplicateScanResult,
    FileEntry,
    KeepStrategy,
    ProgressCallback,
    ScanWarning,
)
from file_warden.utils import LOGGER_NAME, unique_destination, validate_directory

logger = logging.getLogger(f"{LOGGER_NAME}.duplicates")


def find_duplicates(
    root: Path,
    *,
    min_size: int = 1,
    include_hidden: bool = False,
    ignore_patterns: Sequence[str] = DEFAULT_IGNORE_PATTERNS,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    progress: ProgressCallback | None = None,
) -> DuplicateScanResult:
    """Find duplicate files via size grouping -> partial hash -> full SHA-256."""
    if min_size < 0:
        raise ValueError("min_size must be non-negative")

    start = time.perf_counter()
    resolved_root = validate_directory(root)
    files, warnings, _, _ = collect_files(
        resolved_root,
        recursive=True,
        include_hidden=include_hidden,
        follow_symlinks=False,
        ignore_patterns=ignore_patterns,
        progress=progress,
    )

    eligible = [entry for entry in files if entry.size >= min_size]

    # Stage 1: Group by exact byte size.
    by_size: dict[int, list[FileEntry]] = defaultdict(list)
    for entry in eligible:
        by_size[entry.size].append(entry)

    size_buckets = [bucket for bucket in by_size.values() if len(bucket) > 1]
    size_candidates = sum(len(bucket) for bucket in size_buckets)

    # Stage 2: Partial hash (size + head + tail) for size-colliding files.
    by_partial: dict[tuple[int, str], list[FileEntry]] = defaultdict(list)
    processed = 0
    for bucket in size_buckets:
        for entry in bucket:
            processed += 1
            if progress is not None:
                progress(processed, size_candidates, f"Partial hash: {entry.path.name}")
            try:
                digest = partial_hash(entry.path, sample_size=sample_size, chunk_size=chunk_size)
            except HashingError as exc:
                warnings.append(ScanWarning(path=entry.path, reason=exc.message))
                continue
            by_partial[(entry.size, digest)].append(entry)

    partial_buckets = [bucket for bucket in by_partial.values() if len(bucket) > 1]
    partial_candidates = sum(len(bucket) for bucket in partial_buckets)

    # Stage 3: Full SHA-256 verification for partial-hash collisions.
    by_full: dict[tuple[int, str], list[FileEntry]] = defaultdict(list)
    processed = 0
    for bucket in partial_buckets:
        for entry in bucket:
            processed += 1
            if progress is not None:
                progress(processed, partial_candidates, f"SHA-256: {entry.path.name}")
            try:
                digest = full_hash(entry.path, chunk_size=chunk_size)
            except HashingError as exc:
                warnings.append(ScanWarning(path=entry.path, reason=exc.message))
                continue
            by_full[(entry.size, digest)].append(entry)

    groups = [
        DuplicateGroup(
            digest=digest,
            file_size=size,
            files=tuple(sorted(bucket, key=lambda item: (item.mtime, str(item.path)))),
        )
        for (size, digest), bucket in by_full.items()
        if len(bucket) > 1
    ]
    groups.sort(key=lambda group: (-group.wasted_bytes, group.digest))

    elapsed = time.perf_counter() - start
    logger.info(
        "Duplicate scan in %s: %d files -> %d size candidates -> %d partial -> %d groups",
        resolved_root,
        len(eligible),
        size_candidates,
        partial_candidates,
        len(groups),
    )
    return DuplicateScanResult(
        root=resolved_root,
        min_size=min_size,
        files_scanned=len(eligible),
        size_candidates=size_candidates,
        partial_hash_candidates=partial_candidates,
        groups=tuple(groups),
        warnings=tuple(warnings),
        duration_seconds=elapsed,
    )


def select_keeper(
    files: Sequence[FileEntry], strategy: KeepStrategy = KeepStrategy.OLDEST
) -> tuple[FileEntry, list[FileEntry]]:
    """Choose one file to keep according to ``strategy`` and return the rest."""
    if not files:
        raise ValueError("Duplicate group must contain at least one file")

    if strategy is KeepStrategy.OLDEST:
        keeper = min(files, key=lambda item: (item.mtime, len(str(item.path)), str(item.path)))
    elif strategy is KeepStrategy.NEWEST:
        keeper = min(files, key=lambda item: (-item.mtime, len(str(item.path)), str(item.path)))
    else:
        keeper = min(files, key=lambda item: (len(str(item.path)), str(item.path), item.mtime))

    redundants = [item for item in files if item.path != keeper.path]
    return keeper, redundants


def resolve_duplicates(
    groups: Sequence[DuplicateGroup],
    *,
    strategy: KeepStrategy = KeepStrategy.OLDEST,
    delete: bool = False,
    move_to: Path | None = None,
    dry_run: bool = True,
) -> DuplicateActionReport:
    """Delete or move redundant duplicate files while preserving one copy per group."""
    if delete and move_to is not None:
        raise FileWardenError(
            "Cannot use --delete and --move-to together.",
            hint="Choose either --delete or --move-to <dir>.",
        )
    if not delete and move_to is None:
        raise FileWardenError(
            "No duplicate action specified.",
            hint="Pass --delete or --move-to <dir>.",
        )

    resolved_move_dir: Path | None = None
    if move_to is not None:
        resolved_move_dir = move_to.expanduser()
        if resolved_move_dir.exists() and not resolved_move_dir.is_dir():
            raise InvalidTargetError(
                f"Move destination is not a directory: {move_to}",
                hint="Provide a directory path for --move-to.",
            )
        if not dry_run:
            resolved_move_dir.mkdir(parents=True, exist_ok=True)
        resolved_move_dir = resolved_move_dir.resolve()

    items: list[DuplicateActionItem] = []
    errors: list[ScanWarning] = []
    reserved: set[Path] = set()

    for group in groups:
        keeper, redundants = select_keeper(group.files, strategy)
        for duplicate in redundants:
            if delete:
                if dry_run:
                    items.append(
                        DuplicateActionItem(
                            kept=keeper.path,
                            target=duplicate.path,
                            destination=None,
                            size=duplicate.size,
                            action="delete",
                            executed=False,
                        )
                    )
                    continue
                try:
                    duplicate.path.unlink()
                    items.append(
                        DuplicateActionItem(
                            kept=keeper.path,
                            target=duplicate.path,
                            destination=None,
                            size=duplicate.size,
                            action="delete",
                            executed=True,
                        )
                    )
                except OSError as exc:
                    logger.warning("Failed to delete %s: %s", duplicate.path, exc)
                    errors.append(ScanWarning(path=duplicate.path, reason=f"Delete failed: {exc}"))
            else:
                assert resolved_move_dir is not None
                candidate = unique_destination(resolved_move_dir / duplicate.path.name)
                while candidate in reserved:
                    stem = candidate.stem
                    candidate = resolved_move_dir / f"{stem}_dup{candidate.suffix}"
                    candidate = unique_destination(candidate)
                reserved.add(candidate)

                if dry_run:
                    items.append(
                        DuplicateActionItem(
                            kept=keeper.path,
                            target=duplicate.path,
                            destination=candidate,
                            size=duplicate.size,
                            action="move",
                            executed=False,
                        )
                    )
                    continue
                try:
                    shutil.move(str(duplicate.path), str(candidate))
                    items.append(
                        DuplicateActionItem(
                            kept=keeper.path,
                            target=duplicate.path,
                            destination=candidate,
                            size=duplicate.size,
                            action="move",
                            executed=True,
                        )
                    )
                except OSError as exc:
                    logger.warning("Failed to move %s: %s", duplicate.path, exc)
                    errors.append(ScanWarning(path=duplicate.path, reason=f"Move failed: {exc}"))

    return DuplicateActionReport(items=tuple(items), errors=tuple(errors), dry_run=dry_run)
