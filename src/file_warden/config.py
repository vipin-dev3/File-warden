"""TOML configuration loading, validation, and initialization for file_warden."""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from file_warden.core.organizer import DEFAULT_TYPE_RULES
from file_warden.core.scanner import DEFAULT_IGNORE_PATTERNS
from file_warden.errors import ConfigError, ConfigValidationError
from file_warden.models import CustomRule, KeepStrategy, OrganizeBy
from file_warden.utils import LOGGER_NAME, parse_size

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

logger = logging.getLogger(f"{LOGGER_NAME}.config")

ENV_CONFIG_VAR = "FILE_WARDEN_CONFIG"

_TOP_LEVEL_KEYS = frozenset({"scan", "dupes", "organize"})
_SCAN_KEYS = frozenset({"top_n", "include_hidden", "follow_symlinks", "ignore_patterns"})
_DUPES_KEYS = frozenset({"min_size", "keep", "include_hidden"})
_ORGANIZE_KEYS = frozenset(
    {"default_by", "recursive", "include_hidden", "type_rules", "custom_rules"}
)
_CUSTOM_RULE_KEYS = frozenset({"name", "destination", "extensions", "patterns"})


@dataclass(frozen=True, slots=True)
class ScanConfig:
    """Configuration defaults for ``file-warden scan``."""

    top_n: int = 10
    include_hidden: bool = False
    follow_symlinks: bool = False
    ignore_patterns: tuple[str, ...] = DEFAULT_IGNORE_PATTERNS


@dataclass(frozen=True, slots=True)
class DupesConfig:
    """Configuration defaults for ``file-warden dupes``."""

    min_size: int = 1
    keep: KeepStrategy = KeepStrategy.OLDEST
    include_hidden: bool = False


@dataclass(frozen=True, slots=True)
class OrganizeConfig:
    """Configuration defaults for ``file-warden organize``."""

    default_by: OrganizeBy = OrganizeBy.TYPE
    recursive: bool = False
    include_hidden: bool = False
    type_rules: dict[str, tuple[str, ...]] = field(default_factory=lambda: dict(DEFAULT_TYPE_RULES))
    custom_rules: tuple[CustomRule, ...] = ()


@dataclass(frozen=True, slots=True)
class FileWardenConfig:
    """Validated top-level file-warden configuration."""

    scan: ScanConfig = field(default_factory=ScanConfig)
    dupes: DupesConfig = field(default_factory=DupesConfig)
    organize: OrganizeConfig = field(default_factory=OrganizeConfig)
    source_path: Path | None = None


def default_config_path() -> Path:
    """Return active config path (``FILE_WARDEN_CONFIG`` or default user path)."""
    env_override = os.environ.get(ENV_CONFIG_VAR)
    if env_override:
        return Path(env_override).expanduser()
    return Path.home() / ".config" / "file-warden" / "config.toml"


def default_config() -> FileWardenConfig:
    """Return a fresh ``FileWardenConfig`` instance populated with defaults."""
    return FileWardenConfig()


def _require_bool(value: Any, key: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigValidationError(f"Expected boolean for '{key}', got {type(value).__name__}")
    return value


def _require_non_neg_int(value: Any, key: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ConfigValidationError(f"Expected non-negative integer for '{key}', got {value!r}")
    return value


def _require_str_tuple(value: Any, key: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigValidationError(f"Expected list of strings for '{key}'")
    return tuple(value)


def _check_unknown_keys(section: Mapping[str, Any], allowed: frozenset[str], prefix: str) -> None:
    unknown = sorted(set(section.keys()) - allowed)
    if unknown:
        joined = ", ".join(f"'{prefix}.{k}'" if prefix else f"'{k}'" for k in unknown)
        raise ConfigValidationError(f"Unknown configuration key(s): {joined}")


def _parse_scan(raw: Any) -> ScanConfig:
    if raw is None:
        return ScanConfig()
    if not isinstance(raw, Mapping):
        raise ConfigValidationError("'scan' section must be a TOML table")
    _check_unknown_keys(raw, _SCAN_KEYS, "scan")

    defaults = ScanConfig()
    top_n = _require_non_neg_int(raw["top_n"], "scan.top_n") if "top_n" in raw else defaults.top_n
    include_hidden = (
        _require_bool(raw["include_hidden"], "scan.include_hidden")
        if "include_hidden" in raw
        else defaults.include_hidden
    )
    follow_symlinks = (
        _require_bool(raw["follow_symlinks"], "scan.follow_symlinks")
        if "follow_symlinks" in raw
        else defaults.follow_symlinks
    )
    ignore_patterns = (
        _require_str_tuple(raw["ignore_patterns"], "scan.ignore_patterns")
        if "ignore_patterns" in raw
        else defaults.ignore_patterns
    )
    return ScanConfig(
        top_n=top_n,
        include_hidden=include_hidden,
        follow_symlinks=follow_symlinks,
        ignore_patterns=ignore_patterns,
    )


def _parse_dupes(raw: Any) -> DupesConfig:
    if raw is None:
        return DupesConfig()
    if not isinstance(raw, Mapping):
        raise ConfigValidationError("'dupes' section must be a TOML table")
    _check_unknown_keys(raw, _DUPES_KEYS, "dupes")

    defaults = DupesConfig()
    if "min_size" in raw:
        raw_min = raw["min_size"]
        if isinstance(raw_min, str):
            try:
                min_size = parse_size(raw_min)
            except ValueError as exc:
                raise ConfigValidationError(
                    f"Invalid size string for 'dupes.min_size': {exc}"
                ) from exc
        else:
            min_size = _require_non_neg_int(raw_min, "dupes.min_size")
    else:
        min_size = defaults.min_size

    if "keep" in raw:
        raw_keep = raw["keep"]
        if not isinstance(raw_keep, str):
            raise ConfigValidationError("'dupes.keep' must be a string")
        try:
            keep = KeepStrategy(raw_keep.lower())
        except ValueError as exc:
            valid = ", ".join(item.value for item in KeepStrategy)
            raise ConfigValidationError(
                f"Invalid 'dupes.keep' value {raw_keep!r}; choose from: {valid}"
            ) from exc
    else:
        keep = defaults.keep

    include_hidden = (
        _require_bool(raw["include_hidden"], "dupes.include_hidden")
        if "include_hidden" in raw
        else defaults.include_hidden
    )
    return DupesConfig(min_size=min_size, keep=keep, include_hidden=include_hidden)


def _parse_type_rules(raw: Any) -> dict[str, tuple[str, ...]]:
    if not isinstance(raw, Mapping):
        raise ConfigValidationError("'organize.type_rules' must be a TOML table")
    rules: dict[str, tuple[str, ...]] = {}
    for category, exts in raw.items():
        if not isinstance(category, str) or not category.strip():
            raise ConfigValidationError("Category names in 'organize.type_rules' must be non-empty")
        ext_tuple = _require_str_tuple(exts, f"organize.type_rules.{category}")
        if not ext_tuple:
            raise ConfigValidationError(
                f"Category 'organize.type_rules.{category}' must list at least one extension"
            )
        normalized = tuple(
            ext.lower() if ext.startswith(".") else f".{ext.lower()}" for ext in ext_tuple
        )
        rules[category] = normalized
    return rules


def _parse_custom_rules(raw: Any) -> tuple[CustomRule, ...]:
    if not isinstance(raw, list):
        raise ConfigValidationError("'organize.custom_rules' must be an array of tables")
    parsed: list[CustomRule] = []
    for idx, item in enumerate(raw):
        prefix = f"organize.custom_rules[{idx}]"
        if not isinstance(item, Mapping):
            raise ConfigValidationError(f"'{prefix}' must be a table")
        _check_unknown_keys(item, _CUSTOM_RULE_KEYS, prefix)

        name = item.get("name")
        destination = item.get("destination")
        if not isinstance(name, str) or not name.strip():
            raise ConfigValidationError(f"'{prefix}.name' must be a non-empty string")
        if not isinstance(destination, str) or not destination.strip():
            raise ConfigValidationError(f"'{prefix}.destination' must be a non-empty string")
        dest_path = Path(destination)
        if dest_path.is_absolute() or ".." in dest_path.parts:
            raise ConfigValidationError(
                f"'{prefix}.destination' must be a safe relative path, got {destination!r}"
            )

        extensions = (
            _require_str_tuple(item["extensions"], f"{prefix}.extensions")
            if "extensions" in item
            else ()
        )
        patterns = (
            _require_str_tuple(item["patterns"], f"{prefix}.patterns") if "patterns" in item else ()
        )
        if not extensions and not patterns:
            raise ConfigValidationError(
                f"'{prefix}' must specify at least one extension or glob pattern"
            )
        parsed.append(
            CustomRule(
                name=name.strip(),
                destination=destination.strip(),
                extensions=extensions,
                patterns=patterns,
            )
        )
    return tuple(parsed)


def _parse_organize(raw: Any) -> OrganizeConfig:
    if raw is None:
        return OrganizeConfig()
    if not isinstance(raw, Mapping):
        raise ConfigValidationError("'organize' section must be a TOML table")
    _check_unknown_keys(raw, _ORGANIZE_KEYS, "organize")

    defaults = OrganizeConfig()
    if "default_by" in raw:
        raw_by = raw["default_by"]
        if not isinstance(raw_by, str):
            raise ConfigValidationError("'organize.default_by' must be a string")
        try:
            default_by = OrganizeBy(raw_by.lower())
        except ValueError as exc:
            valid = ", ".join(item.value for item in OrganizeBy)
            raise ConfigValidationError(
                f"Invalid 'organize.default_by' value {raw_by!r}; choose from: {valid}"
            ) from exc
    else:
        default_by = defaults.default_by

    recursive = (
        _require_bool(raw["recursive"], "organize.recursive")
        if "recursive" in raw
        else defaults.recursive
    )
    include_hidden = (
        _require_bool(raw["include_hidden"], "organize.include_hidden")
        if "include_hidden" in raw
        else defaults.include_hidden
    )
    type_rules = (
        _parse_type_rules(raw["type_rules"]) if "type_rules" in raw else defaults.type_rules
    )
    custom_rules = (
        _parse_custom_rules(raw["custom_rules"]) if "custom_rules" in raw else defaults.custom_rules
    )
    return OrganizeConfig(
        default_by=default_by,
        recursive=recursive,
        include_hidden=include_hidden,
        type_rules=type_rules,
        custom_rules=custom_rules,
    )


def validate_config_data(
    data: Mapping[str, Any], *, source_path: Path | None = None
) -> FileWardenConfig:
    """Validate raw parsed TOML data and return a ``FileWardenConfig``."""
    _check_unknown_keys(data, _TOP_LEVEL_KEYS, "")
    return FileWardenConfig(
        scan=_parse_scan(data.get("scan")),
        dupes=_parse_dupes(data.get("dupes")),
        organize=_parse_organize(data.get("organize")),
        source_path=source_path,
    )


def load_config(path: Path | None = None) -> FileWardenConfig:
    """Load and validate TOML config from ``path``, ``FILE_WARDEN_CONFIG``, or default."""
    explicit = path is not None or bool(os.environ.get(ENV_CONFIG_VAR))
    target = path.expanduser() if path is not None else default_config_path()

    if not target.exists():
        if explicit:
            raise ConfigError(
                f"Configuration file not found: {target}",
                hint="Pass a valid --config path or run 'file-warden config init'.",
            )
        logger.debug("No config file at %s; using built-in defaults", target)
        return default_config()

    if not target.is_file():
        raise ConfigError(f"Configuration path is not a file: {target}")

    try:
        raw_bytes = target.read_bytes()
        data = tomllib.loads(raw_bytes.decode("utf-8"))
    except OSError as exc:
        raise ConfigError(f"Unable to read configuration file {target}: {exc}") from exc
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(
            f"Invalid TOML syntax in {target}: {exc}",
            hint="Fix the TOML syntax or regenerate with 'file-warden config init --force'.",
        ) from exc

    logger.debug("Loaded configuration from %s", target)
    return validate_config_data(data, source_path=target.resolve())


def render_default_toml() -> str:
    """Render a commented default ``config.toml`` matching built-in defaults."""
    ignore_list = ", ".join(f'"{item}"' for item in DEFAULT_IGNORE_PATTERNS)
    lines = [
        "# file-warden configuration file",
        "# Default location: ~/.config/file-warden/config.toml",
        "",
        "[scan]",
        "top_n = 10",
        "include_hidden = false",
        "follow_symlinks = false",
        f"ignore_patterns = [{ignore_list}]",
        "",
        "[dupes]",
        "# Accepts integer bytes or size strings such as '1KB' or '10MiB'",
        "min_size = 1",
        'keep = "oldest" # oldest | newest | shortest',
        "include_hidden = false",
        "",
        "[organize]",
        'default_by = "type" # type | date | ext | custom',
        "recursive = false",
        "include_hidden = false",
        "",
        "[organize.type_rules]",
    ]
    for category, exts in DEFAULT_TYPE_RULES.items():
        ext_list = ", ".join(f'"{ext}"' for ext in exts)
        lines.append(f"{category} = [{ext_list}]")
    lines.extend(
        [
            "",
            "# Example custom rules used by `file-warden organize <path> --by custom`:",
            "# [[organize.custom_rules]]",
            '# name = "logs"',
            '# destination = "Logs"',
            '# extensions = [".log"]',
            '# patterns = ["*.log.*"]',
            "",
        ]
    )
    return "\n".join(lines)


def init_config(path: Path | None = None, *, force: bool = False) -> Path:
    """Create a default TOML config file at ``path`` (or the default location)."""
    target = path.expanduser() if path is not None else default_config_path()
    if target.exists() and not force:
        raise ConfigError(
            f"Configuration file already exists: {target}",
            hint="Pass --force to overwrite the existing configuration file.",
        )
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_default_toml(), encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Failed to write configuration file {target}: {exc}") from exc
    return target.resolve()


def config_to_dict(cfg: FileWardenConfig) -> dict[str, Any]:
    """Convert a ``FileWardenConfig`` into a JSON/TOML-friendly dictionary."""
    return {
        "source_path": str(cfg.source_path) if cfg.source_path else "<built-in defaults>",
        "scan": {
            "top_n": cfg.scan.top_n,
            "include_hidden": cfg.scan.include_hidden,
            "follow_symlinks": cfg.scan.follow_symlinks,
            "ignore_patterns": list(cfg.scan.ignore_patterns),
        },
        "dupes": {
            "min_size": cfg.dupes.min_size,
            "keep": cfg.dupes.keep.value,
            "include_hidden": cfg.dupes.include_hidden,
        },
        "organize": {
            "default_by": cfg.organize.default_by.value,
            "recursive": cfg.organize.recursive,
            "include_hidden": cfg.organize.include_hidden,
            "type_rules": {k: list(v) for k, v in cfg.organize.type_rules.items()},
            "custom_rules": [
                {
                    "name": rule.name,
                    "destination": rule.destination,
                    "extensions": list(rule.extensions),
                    "patterns": list(rule.patterns),
                }
                for rule in cfg.organize.custom_rules
            ],
        },
    }
