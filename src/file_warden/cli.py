"""Thin Typer CLI layer with Rich formatting and friendly error handling."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.table import Table

from file_warden import __version__
from file_warden.config import (
    FileWardenConfig,
    config_to_dict,
    default_config_path,
    init_config,
    load_config,
)
from file_warden.core.duplicates import find_duplicates, resolve_duplicates
from file_warden.core.organizer import organize_directory, undo_organize
from file_warden.core.scanner import scan_directory
from file_warden.errors import FileWardenError, UserCancelledError
from file_warden.models import (
    DuplicateActionReport,
    DuplicateScanResult,
    KeepStrategy,
    OrganizeBy,
    OrganizeReport,
    ProgressCallback,
    ScanReport,
    UndoReport,
)
from file_warden.utils import LOGGER_NAME, configure_logging, format_bytes, parse_size

logger = logging.getLogger(f"{LOGGER_NAME}.cli")

T = TypeVar("T")


@dataclass
class CLIState:
    """Global options propagated through Typer's context object."""

    verbose: bool = False
    quiet: bool = False
    config_path: Path | None = None
    config: FileWardenConfig | None = None


app = typer.Typer(
    name="file_warden",
    help=(
        "Developer utility to scan directories, find duplicate files, "
        "and organize folders by configurable rules.\n\n"
        "[bold]Examples:[/bold]\n"
        "  file-warden scan ./downloads\n"
        "  file-warden dupes ./downloads --min-size 1MB --dry-run\n"
        "  file-warden organize ./downloads --by type --dry-run\n"
        "  file-warden config init"
    ),
    no_args_is_help=True,
    rich_markup_mode="rich",
)

config_app = typer.Typer(
    name="config",
    help="Inspect or initialize the file-warden TOML configuration file.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
app.add_typer(config_app, name="config")


def _out_console(state: CLIState) -> Console:
    return Console(quiet=state.quiet)


def _err_console() -> Console:
    return Console(stderr=True)


def _get_state(ctx: typer.Context) -> CLIState:
    if isinstance(ctx.obj, CLIState):
        return ctx.obj
    return CLIState()


def _load_effective_config(state: CLIState) -> FileWardenConfig:
    if state.config is None:
        state.config = load_config(state.config_path)
    return state.config


def _render_error(err: FileWardenError) -> None:
    console = _err_console()
    body = f"[bold red]{err.message}[/bold red]"
    if err.hint:
        body = f"{body}\n[dim]Hint: {err.hint}[/dim]"
    console.print(Panel(body, title="file-warden error", border_style="red", expand=False))


def _run_safe(fn: Callable[[], T]) -> T:
    try:
        return fn()
    except FileWardenError as exc:
        logger.debug("Handled file-warden error: %s", exc.message, exc_info=True)
        _render_error(exc)
        raise typer.Exit(code=exc.exit_code) from None
    except ValueError as exc:
        logger.debug("Invalid input error: %s", exc, exc_info=True)
        _render_error(FileWardenError(str(exc), exit_code=2))
        raise typer.Exit(code=2) from None
    except OSError as exc:
        logger.debug("Unexpected OS error: %s", exc, exc_info=True)
        _render_error(FileWardenError(f"Filesystem error: {exc}", exit_code=1))
        raise typer.Exit(code=1) from None


def _run_with_progress(
    state: CLIState,
    label: str,
    worker: Callable[[ProgressCallback], T],
) -> T:
    if state.quiet:
        return worker(lambda _done, _total, _desc: None)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("{task.completed} files"),
        TimeElapsedColumn(),
        transient=True,
    ) as progress:
        task_id = progress.add_task(label, total=None)

        def callback(completed: int, total: int, description: str) -> None:
            progress.update(
                task_id,
                completed=completed,
                total=total if total > 0 else None,
                description=description or label,
            )

        return worker(callback)


def _version_callback(value: bool) -> None:
    if value:
        Console().print(f"file-warden {__version__}")
        raise typer.Exit()


@app.callback()
def main_callback(
    ctx: typer.Context,
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable verbose debug logging.",
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Suppress non-error output.",
    ),
    config: Path | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to a custom TOML configuration file.",
    ),
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Show the file-warden version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """Global options for all file-warden commands."""
    if verbose and quiet:
        _render_error(
            FileWardenError(
                "Options --verbose and --quiet cannot be used together.",
                hint="Choose either --verbose for debug logs or --quiet for minimal output.",
                exit_code=2,
            )
        )
        raise typer.Exit(code=2)

    configure_logging(verbose=verbose, quiet=quiet)
    ctx.obj = CLIState(verbose=verbose, quiet=quiet, config_path=config)


def _rel_path(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _render_scan_report(console: Console, report: ScanReport) -> None:
    summary = Table.grid(padding=(0, 2))
    summary.add_column(style="bold cyan")
    summary.add_column()
    summary.add_row("Directory:", str(report.root))
    summary.add_row("Files:", f"{report.total_files:,}")
    summary.add_row("Directories:", f"{report.total_dirs:,}")
    summary.add_row("Total Size:", format_bytes(report.total_size))
    summary.add_row("Symlinks:", f"{report.symlink_count:,}")
    summary.add_row("Elapsed:", f"{report.duration_seconds:.3f}s")
    console.print(Panel(summary, title="Scan Summary", border_style="cyan", expand=False))

    if report.largest_files:
        largest_table = Table(title=f"Top {len(report.largest_files)} Largest Files")
        largest_table.add_column("#", justify="right", style="dim")
        largest_table.add_column("Size", justify="right", style="green")
        largest_table.add_column("Path", overflow="fold")
        for idx, entry in enumerate(report.largest_files, start=1):
            largest_table.add_row(
                str(idx), format_bytes(entry.size), _rel_path(entry.path, report.root)
            )
        console.print(largest_table)

    if report.extension_stats:
        ext_table = Table(title="Breakdown by Extension (Top 10)")
        ext_table.add_column("Extension", style="magenta")
        ext_table.add_column("Files", justify="right")
        ext_table.add_column("Total Size", justify="right", style="green")
        for stat in report.extension_stats[:10]:
            ext_table.add_row(stat.extension, f"{stat.count:,}", format_bytes(stat.total_size))
        console.print(ext_table)

    if report.warnings:
        console.print(
            f"[yellow]Warnings ({len(report.warnings)}):[/yellow] "
            "some entries could not be read (re-run with --verbose for details)."
        )
        for warning in report.warnings[:5]:
            logger.info("Scan warning: %s (%s)", warning.path, warning.reason)


@app.command(
    help=(
        "Scan a directory and report file counts, extension stats, and largest files.\n\n"
        "[bold]Examples:[/bold]\n"
        "  file-warden scan ./downloads\n"
        "  file-warden scan . --top 20 --hidden\n"
        "  file-warden scan /var/log --follow-symlinks"
    )
)
def scan(
    ctx: typer.Context,
    path: Path = typer.Argument(..., help="Target directory to scan."),
    top: int | None = typer.Option(
        None,
        "--top",
        "-n",
        min=0,
        help="Number of largest files to list (defaults to config scan.top_n).",
    ),
    hidden: bool | None = typer.Option(
        None,
        "--hidden/--no-hidden",
        help="Include hidden dotfiles and dot-directories.",
    ),
    follow_symlinks: bool | None = typer.Option(
        None,
        "--follow-symlinks/--no-follow-symlinks",
        help="Follow symbolic links (with loop protection).",
    ),
) -> None:
    """Scan a directory and print summary statistics and largest files."""
    state = _get_state(ctx)
    console = _out_console(state)

    def _execute() -> ScanReport:
        cfg = _load_effective_config(state)
        return _run_with_progress(
            state,
            "Scanning files",
            lambda cb: scan_directory(
                path,
                top_n=top if top is not None else cfg.scan.top_n,
                include_hidden=hidden if hidden is not None else cfg.scan.include_hidden,
                follow_symlinks=(
                    follow_symlinks if follow_symlinks is not None else cfg.scan.follow_symlinks
                ),
                ignore_patterns=cfg.scan.ignore_patterns,
                progress=cb,
            ),
        )

    report = _run_safe(_execute)
    _render_scan_report(console, report)


def _render_dupes_scan(console: Console, result: DuplicateScanResult) -> None:
    summary = Table.grid(padding=(0, 2))
    summary.add_column(style="bold cyan")
    summary.add_column()
    summary.add_row("Directory:", str(result.root))
    summary.add_row(
        "Files Scanned:", f"{result.files_scanned:,} (>= {format_bytes(result.min_size)})"
    )
    summary.add_row("Size Candidates:", f"{result.size_candidates:,}")
    summary.add_row("Partial-Hash Candidates:", f"{result.partial_hash_candidates:,}")
    summary.add_row("Duplicate Groups:", f"{len(result.groups):,}")
    summary.add_row("Redundant Files:", f"{result.total_duplicate_files:,}")
    summary.add_row(
        "Reclaimable Space:", f"[green]{format_bytes(result.total_wasted_bytes)}[/green]"
    )
    summary.add_row("Elapsed:", f"{result.duration_seconds:.3f}s")
    console.print(Panel(summary, title="Duplicate Scan", border_style="cyan", expand=False))

    if not result.groups:
        console.print("[green]No duplicate files found.[/green]")
        return

    table = Table(title="Duplicate Groups")
    table.add_column("Group", justify="right", style="dim")
    table.add_column("Size", justify="right", style="green")
    table.add_column("SHA-256", style="magenta")
    table.add_column("Files", overflow="fold")
    for idx, group in enumerate(result.groups, start=1):
        paths = "\n".join(_rel_path(entry.path, result.root) for entry in group.files)
        table.add_row(str(idx), format_bytes(group.file_size), group.digest[:12], paths)
    console.print(table)


def _render_dupes_action(
    console: Console, action_report: DuplicateActionReport, root: Path
) -> None:
    title = "Duplicate Cleanup (Dry Run)" if action_report.dry_run else "Duplicate Cleanup"
    table = Table(title=title)
    table.add_column("Action", style="yellow")
    table.add_column("Size", justify="right", style="green")
    table.add_column("Target", overflow="fold")
    table.add_column("Kept / Destination", overflow="fold")
    for item in action_report.items:
        detail = f"kept: {_rel_path(item.kept, root)}"
        if item.destination is not None:
            detail = f"dest: {_rel_path(item.destination, root)}\n{detail}"
        table.add_row(
            item.action.upper(),
            format_bytes(item.size),
            _rel_path(item.target, root),
            detail,
        )
    console.print(table)
    verb = "Would reclaim" if action_report.dry_run else "Reclaimed"
    console.print(
        f"[bold]{verb}[/bold] {format_bytes(action_report.reclaimed_bytes)} "
        f"across {len(action_report.items)} file(s)."
    )
    if action_report.errors:
        console.print(f"[red]{len(action_report.errors)} error(s) occurred.[/red]")


@app.command(
    help=(
        "Find duplicate files using a 3-stage pipeline "
        "(size -> partial hash -> full SHA-256).\n\n"
        "[bold]Examples:[/bold]\n"
        "  file-warden dupes ./downloads\n"
        "  file-warden dupes ./downloads --min-size 100KB\n"
        "  file-warden dupes ./downloads --move-to ./dupes_trash --dry-run\n"
        "  file-warden dupes ./downloads --delete --keep oldest --yes"
    )
)
def dupes(
    ctx: typer.Context,
    path: Path = typer.Argument(..., help="Directory to scan for duplicate files."),
    min_size: str | None = typer.Option(
        None,
        "--min-size",
        help="Minimum file size to inspect (e.g., 1024, 10KB, 5MiB).",
    ),
    delete: bool = typer.Option(
        False,
        "--delete",
        help="Delete redundant duplicate files (keeps one copy per group).",
    ),
    move_to: Path | None = typer.Option(
        None,
        "--move-to",
        help="Move redundant duplicate files into this directory.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Preview delete/move actions without modifying the filesystem.",
    ),
    keep: KeepStrategy | None = typer.Option(
        None,
        "--keep",
        case_sensitive=False,
        help="Which file to preserve per group: oldest, newest, or shortest.",
    ),
    hidden: bool | None = typer.Option(
        None,
        "--hidden/--no-hidden",
        help="Include hidden files.",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Skip confirmation prompts for destructive actions.",
    ),
) -> None:
    """Detect and optionally clean up duplicate files."""
    state = _get_state(ctx)
    console = _out_console(state)

    def _run() -> None:
        if delete and move_to is not None:
            raise FileWardenError(
                "Options --delete and --move-to cannot be used together.",
                hint="Pick either --delete or --move-to <dir>.",
                exit_code=2,
            )

        cfg = _load_effective_config(state)
        resolved_min_size = parse_size(min_size) if min_size is not None else cfg.dupes.min_size
        resolved_keep = keep if keep is not None else cfg.dupes.keep
        resolved_hidden = hidden if hidden is not None else cfg.dupes.include_hidden

        scan_result = _run_with_progress(
            state,
            "Finding duplicates",
            lambda cb: find_duplicates(
                path,
                min_size=resolved_min_size,
                include_hidden=resolved_hidden,
                ignore_patterns=cfg.scan.ignore_patterns,
                progress=cb,
            ),
        )
        _render_dupes_scan(console, scan_result)

        if not (delete or move_to is not None) or not scan_result.groups:
            return

        if dry_run:
            preview = resolve_duplicates(
                scan_result.groups,
                strategy=resolved_keep,
                delete=delete,
                move_to=move_to,
                dry_run=True,
            )
            _render_dupes_action(console, preview, scan_result.root)
            return

        if not yes:
            action_desc = "permanently delete" if delete else f"move to '{move_to}'"
            confirmed = typer.confirm(
                f"About to {action_desc} {scan_result.total_duplicate_files} duplicate file(s) "
                f"({format_bytes(scan_result.total_wasted_bytes)}). Continue?",
                default=False,
            )
            if not confirmed:
                raise UserCancelledError("Operation cancelled by user.")

        action_report = resolve_duplicates(
            scan_result.groups,
            strategy=resolved_keep,
            delete=delete,
            move_to=move_to,
            dry_run=False,
        )
        _render_dupes_action(console, action_report, scan_result.root)

    _run_safe(_run)


def _render_organize_report(console: Console, report: OrganizeReport) -> None:
    if not report.moves:
        console.print("[green]No files needed organizing.[/green]")
    else:
        title = (
            "Organize Preview (Dry Run)" if report.dry_run else f"Organized ({report.mode.value})"
        )
        table = Table(title=title)
        table.add_column("Category", style="cyan")
        table.add_column("Source", overflow="fold")
        table.add_column("Destination", overflow="fold", style="green")
        for move in report.moves:
            table.add_row(
                move.category,
                _rel_path(move.source, report.root),
                _rel_path(move.destination, report.root),
            )
        console.print(table)
        verb = "Planned" if report.dry_run else "Moved"
        console.print(f"[bold]{verb}[/bold] {len(report.moves)} file(s).")

    if report.undo_log_path is not None:
        console.print(f"[dim]Undo log saved to {report.undo_log_path}[/dim]")

    if report.skipped:
        console.print(f"[yellow]Skipped {len(report.skipped)} item(s).[/yellow]")


def _render_undo_report(console: Console, report: UndoReport) -> None:
    title = "Undo Preview (Dry Run)" if report.dry_run else "Undo Complete"
    table = Table(title=title)
    table.add_column("Moved Back From", overflow="fold")
    table.add_column("Restored To", overflow="fold", style="green")
    for move in report.restored:
        table.add_row(
            _rel_path(move.source, report.root),
            _rel_path(move.destination, report.root),
        )
    console.print(table)
    verb = "Would restore" if report.dry_run else "Restored"
    console.print(
        f"[bold]{verb}[/bold] {len(report.restored)} file(s); "
        f"removed {len(report.removed_dirs)} empty folder(s)."
    )
    if report.errors:
        console.print(f"[red]{len(report.errors)} restore error(s) occurred.[/red]")


@app.command(
    help=(
        "Organize files into folders by type, date, extension, or custom config rules.\n\n"
        "[bold]Examples:[/bold]\n"
        "  file-warden organize ./downloads --by type --dry-run\n"
        "  file-warden organize ./downloads --by date --yes\n"
        "  file-warden organize ./downloads --by custom --recursive\n"
        "  file-warden organize ./downloads --undo"
    )
)
def organize(
    ctx: typer.Context,
    path: Path = typer.Argument(..., help="Directory to organize (or undo)."),
    by: OrganizeBy | None = typer.Option(
        None,
        "--by",
        case_sensitive=False,
        help="Grouping strategy: type, date, ext, or custom.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Preview moves (or undo) without changing files.",
    ),
    undo: bool = typer.Option(
        False,
        "--undo",
        help="Revert the most recent organize run using the undo log.",
    ),
    recursive: bool | None = typer.Option(
        None,
        "--recursive/--no-recursive",
        help="Include files in nested subdirectories.",
    ),
    hidden: bool | None = typer.Option(
        None,
        "--hidden/--no-hidden",
        help="Include hidden files.",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Skip confirmation prompt before moving files.",
    ),
) -> None:
    """Sort files into folders or revert a previous organize operation."""
    state = _get_state(ctx)
    console = _out_console(state)

    def _run() -> None:
        cfg = _load_effective_config(state)
        if undo:
            preview_undo = undo_organize(path, dry_run=True)
            if dry_run:
                _render_undo_report(console, preview_undo)
                return
            if preview_undo.restored and not yes:
                confirmed = typer.confirm(
                    f"Restore {len(preview_undo.restored)} file(s) from undo log?",
                    default=False,
                )
                if not confirmed:
                    raise UserCancelledError("Undo cancelled by user.")
            undo_report = undo_organize(path, dry_run=False)
            _render_undo_report(console, undo_report)
            return

        resolved_by = by if by is not None else cfg.organize.default_by
        resolved_recursive = recursive if recursive is not None else cfg.organize.recursive
        resolved_hidden = hidden if hidden is not None else cfg.organize.include_hidden

        if resolved_by is OrganizeBy.CUSTOM and not cfg.organize.custom_rules:
            raise FileWardenError(
                "No custom rules configured for '--by custom'.",
                hint="Add [[organize.custom_rules]] entries to your config.toml.",
                exit_code=4,
            )

        preview = organize_directory(
            path,
            by=resolved_by,
            recursive=resolved_recursive,
            include_hidden=resolved_hidden,
            dry_run=True,
            type_rules=cfg.organize.type_rules,
            custom_rules=cfg.organize.custom_rules,
            ignore_patterns=cfg.scan.ignore_patterns,
        )

        if dry_run or not preview.moves:
            _render_organize_report(console, preview)
            return

        if not yes:
            confirmed = typer.confirm(
                f"Move {len(preview.moves)} file(s) in '{preview.root}' by {resolved_by.value}?",
                default=False,
            )
            if not confirmed:
                raise UserCancelledError("Organize cancelled by user.")

        report = _run_with_progress(
            state,
            "Organizing files",
            lambda cb: organize_directory(
                path,
                by=resolved_by,
                recursive=resolved_recursive,
                include_hidden=resolved_hidden,
                dry_run=False,
                type_rules=cfg.organize.type_rules,
                custom_rules=cfg.organize.custom_rules,
                ignore_patterns=cfg.scan.ignore_patterns,
                progress=cb,
            ),
        )
        _render_organize_report(console, report)

    _run_safe(_run)


@config_app.command(
    "show",
    help=(
        "Display the active resolved configuration.\n\n"
        "[bold]Examples:[/bold]\n"
        "  file-warden config show\n"
        "  file-warden --config ./custom.toml config show"
    ),
)
def config_show(ctx: typer.Context) -> None:
    """Show the active file-warden configuration."""
    state = _get_state(ctx)
    console = _out_console(state)

    def _run() -> dict[str, Any]:
        cfg = _load_effective_config(state)
        return config_to_dict(cfg)

    data = _run_safe(_run)
    console.print(f"[bold cyan]Config Source:[/bold cyan] {data['source_path']}")
    table = Table(title="Effective Configuration")
    table.add_column("Section / Key", style="cyan")
    table.add_column("Value", overflow="fold")
    for section in ("scan", "dupes", "organize"):
        sec_data = data[section]
        for key, value in sec_data.items():
            table.add_row(f"{section}.{key}", repr(value))
    console.print(table)


@config_app.command(
    "init",
    help=(
        "Create a default TOML configuration file at ~/.config/file-warden/config.toml "
        "(or --config PATH).\n\n"
        "[bold]Examples:[/bold]\n"
        "  file-warden config init\n"
        "  file-warden config init --force"
    ),
)
def config_init(
    ctx: typer.Context,
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Overwrite an existing configuration file.",
    ),
) -> None:
    """Initialize a default file-warden TOML configuration file."""
    state = _get_state(ctx)
    console = _out_console(state)
    target = state.config_path if state.config_path is not None else default_config_path()
    created = _run_safe(lambda: init_config(target, force=force))
    console.print(f"[green]Created configuration file:[/green] {created}")


def main() -> None:
    """Invoke the Typer CLI application."""
    app()
