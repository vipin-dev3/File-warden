"""Rule-based directory organizer with collision safety and undo rollback."""

from __future__ import annotations

import fnmatch
import json
import logging
import shutil
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from file_warden.core.scanner import DEFAULT_IGNORE_PATTERNS, collect_files
from file_warden.errors import UndoError
from file_warden.models import (
    CustomRule,
    FileEntry,
    OrganizeBy,
    OrganizeReport,
    PlannedMove,
    ProgressCallback,
    ScanWarning,
    UndoReport,
)
from file_warden.utils import LOGGER_NAME, unique_destination, validate_directory

logger = logging.getLogger(f"{LOGGER_NAME}.organizer")

UNDO_LOG_FILENAME = ".file-warden-undo.json"

DEFAULT_TYPE_RULES: dict[str, tuple[str, ...]] = {
    "Documents": (".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".csv", ".xlsx", ".pptx"),
    "Images": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".heic"),
    "Videos": (".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".wmv"),
    "Audio": (".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".opus"),
    "Archives": (".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar"),
    "Code": (
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".rs",
        ".go",
        ".java",
        ".c",
        ".cpp",
        ".h",
        ".html",
        ".css",
        ".json",
        ".toml",
        ".yaml",
        ".yml",
        ".sh",
        ".ps1",
    ),
    "Installers": (".exe", ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".appimage"),
}


def _build_ext_lookup(type_rules: Mapping[str, Sequence[str]]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for category, extensions in type_rules.items():
        for ext in extensions:
            normalized = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
            lookup[normalized] = category
    return lookup


def _resolve_category(
    entry: FileEntry,
    *,
    by: OrganizeBy,
    ext_lookup: Mapping[str, str],
    custom_rules: Sequence[CustomRule],
) -> str | None:
    if by is OrganizeBy.TYPE:
        return ext_lookup.get(entry.extension, "Other")
    if by is OrganizeBy.DATE:
        dt = datetime.fromtimestamp(entry.mtime)
        return str(Path(f"{dt.year:04d}") / f"{dt.month:02d}")
    if by is OrganizeBy.EXT:
        return entry.extension.lstrip(".") if entry.extension != "<none>" else "no_extension"
    for rule in custom_rules:
        normalized_exts = {
            ext.lower() if ext.startswith(".") else f".{ext.lower()}" for ext in rule.extensions
        }
        if entry.extension in normalized_exts:
            return rule.destination
        if any(fnmatch.fnmatch(entry.path.name, pattern) for pattern in rule.patterns):
            return rule.destination
    return None


def _reserve_unique(candidate: Path, reserved: set[Path]) -> Path:
    resolved_candidate = unique_destination(candidate)
    if resolved_candidate not in reserved:
        reserved.add(resolved_candidate)
        return resolved_candidate
    stem = candidate.stem
    suffix = candidate.suffix
    parent = candidate.parent
    counter = 1
    while True:
        alt = parent / f"{stem} ({counter}){suffix}"
        if not alt.exists() and not alt.is_symlink() and alt not in reserved:
            reserved.add(alt)
            return alt
        counter += 1


def organize_directory(
    root: Path,
    *,
    by: OrganizeBy = OrganizeBy.TYPE,
    recursive: bool = False,
    include_hidden: bool = False,
    dry_run: bool = True,
    type_rules: Mapping[str, Sequence[str]] | None = None,
    custom_rules: Sequence[CustomRule] = (),
    ignore_patterns: Sequence[str] = DEFAULT_IGNORE_PATTERNS,
    progress: ProgressCallback | None = None,
) -> OrganizeReport:
    """Sort files in ``root`` into subfolders by type, date, extension, or custom rules."""
    resolved_root = validate_directory(root)
    active_type_rules = type_rules if type_rules is not None else DEFAULT_TYPE_RULES
    ext_lookup = _build_ext_lookup(active_type_rules)

    effective_ignores = tuple(dict.fromkeys([*ignore_patterns, UNDO_LOG_FILENAME]))
    files, warnings, _, _ = collect_files(
        resolved_root,
        recursive=recursive,
        include_hidden=include_hidden,
        follow_symlinks=False,
        ignore_patterns=effective_ignores,
        progress=progress,
    )

    planned: list[PlannedMove] = []
    skipped: list[ScanWarning] = list(warnings)
    reserved: set[Path] = set()

    for entry in sorted(files, key=lambda item: str(item.path)):
        category = _resolve_category(
            entry,
            by=by,
            ext_lookup=ext_lookup,
            custom_rules=custom_rules,
        )
        if category is None:
            skipped.append(ScanWarning(path=entry.path, reason="No custom rule matched"))
            continue

        dest_dir = (resolved_root / category).resolve()
        if not dest_dir.is_relative_to(resolved_root):
            skipped.append(
                ScanWarning(
                    path=entry.path,
                    reason=f"Destination escapes target root: {category}",
                )
            )
            continue

        if entry.path.parent.resolve() == dest_dir:
            logger.debug("Already organized: %s", entry.path)
            continue

        dest_path = _reserve_unique(dest_dir / entry.path.name, reserved)
        planned.append(
            PlannedMove(
                source=entry.path,
                destination=dest_path,
                category=category,
                size=entry.size,
            )
        )

    if dry_run or not planned:
        return OrganizeReport(
            root=resolved_root,
            mode=by,
            moves=tuple(planned),
            skipped=tuple(skipped),
            dry_run=dry_run,
            undo_log_path=None,
        )

    executed: list[PlannedMove] = []
    total = len(planned)
    for idx, move in enumerate(planned, start=1):
        if progress is not None:
            progress(idx, total, f"Moving {move.source.name}")
        try:
            move.destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(move.source), str(move.destination))
            executed.append(move)
        except OSError as exc:
            logger.warning("Failed to move %s -> %s: %s", move.source, move.destination, exc)
            skipped.append(ScanWarning(path=move.source, reason=f"Move failed: {exc}"))

    undo_path: Path | None = None
    if executed:
        undo_path = resolved_root / UNDO_LOG_FILENAME
        payload = {
            "version": 1,
            "root": str(resolved_root),
            "mode": by.value,
            "timestamp": datetime.now().isoformat(),
            "moves": [
                {
                    "source": str(move.source),
                    "destination": str(move.destination),
                    "category": move.category,
                    "size": move.size,
                }
                for move in executed
            ],
        }
        tmp_undo = resolved_root / f"{UNDO_LOG_FILENAME}.tmp"
        tmp_undo.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_undo.replace(undo_path)
        logger.info("Wrote undo log to %s (%d moves)", undo_path, len(executed))

    return OrganizeReport(
        root=resolved_root,
        mode=by,
        moves=tuple(executed),
        skipped=tuple(skipped),
        dry_run=False,
        undo_log_path=undo_path,
    )


def _prune_empty_parents(directory: Path, stop_at: Path, removed: list[Path]) -> None:
    current = directory
    while current != stop_at and current.is_relative_to(stop_at):
        try:
            if current.is_dir() and not any(current.iterdir()):
                current.rmdir()
                removed.append(current)
                current = current.parent
            else:
                break
        except OSError:
            break


def undo_organize(root: Path, *, dry_run: bool = False) -> UndoReport:
    """Revert the most recent organize run recorded in ``root/.file-warden-undo.json``."""
    resolved_root = validate_directory(root)
    undo_path = resolved_root / UNDO_LOG_FILENAME
    if not undo_path.exists():
        raise UndoError(
            f"No undo log found at {undo_path}",
            hint="Run 'file-warden organize <path>' without --dry-run before using --undo.",
        )

    try:
        raw_data: Any = json.loads(undo_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UndoError(f"Failed to read undo log {undo_path}: {exc}") from exc

    if not isinstance(raw_data, dict) or not isinstance(raw_data.get("moves"), list):
        raise UndoError(f"Invalid undo log format in {undo_path}")

    parsed_moves: list[PlannedMove] = []
    for item in raw_data["moves"]:
        if not isinstance(item, dict):
            raise UndoError(f"Corrupt move entry in {undo_path}")
        try:
            src = Path(str(item["source"])).resolve()
            dst = Path(str(item["destination"])).resolve()
            cat = str(item.get("category", ""))
            size = int(item.get("size", 0))
        except (KeyError, TypeError, ValueError) as exc:
            raise UndoError(f"Malformed move entry in {undo_path}: {exc}") from exc

        if not src.is_relative_to(resolved_root) or not dst.is_relative_to(resolved_root):
            raise UndoError(f"Undo entry escapes target root {resolved_root}: {src} / {dst}")
        parsed_moves.append(PlannedMove(source=src, destination=dst, category=cat, size=size))

    restored: list[PlannedMove] = []
    errors: list[ScanWarning] = []
    removed_dirs: list[Path] = []

    for move in reversed(parsed_moves):
        if not move.destination.exists():
            errors.append(
                ScanWarning(
                    path=move.destination,
                    reason="Moved file no longer exists; cannot restore",
                )
            )
            continue

        restore_target = unique_destination(move.source)
        if dry_run:
            restored.append(
                PlannedMove(
                    source=move.destination,
                    destination=restore_target,
                    category=move.category,
                    size=move.size,
                )
            )
            continue

        try:
            restore_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(move.destination), str(restore_target))
            restored.append(
                PlannedMove(
                    source=move.destination,
                    destination=restore_target,
                    category=move.category,
                    size=move.size,
                )
            )
            _prune_empty_parents(move.destination.parent, resolved_root, removed_dirs)
        except OSError as exc:
            errors.append(ScanWarning(path=move.destination, reason=f"Restore failed: {exc}"))

    if not dry_run and not errors:
        try:
            undo_path.unlink()
        except OSError as exc:
            errors.append(ScanWarning(path=undo_path, reason=f"Could not remove undo log: {exc}"))

    return UndoReport(
        root=resolved_root,
        undo_log_path=undo_path,
        restored=tuple(restored),
        removed_dirs=tuple(dict.fromkeys(removed_dirs)),
        errors=tuple(errors),
        dry_run=dry_run,
    )
