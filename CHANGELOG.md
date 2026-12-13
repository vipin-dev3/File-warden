# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.1] - 2026-12-13

### Fixed
- Catch `PermissionError` inside `validate_directory` and map it to `PermissionDeniedError` consistently across Python 3.10–3.14.
- Use Python 3.10-compatible environment markers in `requirements-dev.txt`.

### Added
- Cross-OS GitHub Actions matrix (`ubuntu-latest`, `macos-latest`, `windows-latest`) on Python 3.10–3.13, plus `pip-audit` dependency vulnerability scan.
- Automated `release.yml` workflow for building sdist/wheel distributions, creating GitHub Releases, and optional PyPI OIDC Trusted Publishing.
- `.github/dependabot.yml` for weekly `pip`, `github-actions`, and `docker` updates.
- Reproducible `docs/generate_assets.py` script for rebuilding terminal screenshots and `demo.gif`.

## [0.1.0] - 2026-12-13

### Added
- Initial installable `src/`-layout package (`file-warden` CLI script and `python -m file_warden` entry point).
- `file-warden scan <path>`: recursive directory summary, extension stats, top-N largest files, symlink-loop protection, and permission-error warning collection.
- `file-warden dupes <path>`: 3-stage duplicate detection (size -> partial head/tail hash -> full SHA-256) with `--min-size`, `--delete`, `--move-to`, `--keep`, `--dry-run`, and `--yes`.
- `file-warden organize <path>`: sorting by `type`, `date`, `ext`, and `custom` rules with collision-safe renaming, `--recursive`, `--dry-run`, and `--undo` via `.file-warden-undo.json`.
- `file-warden config show|init`: TOML configuration loading, strict schema validation, and commented config generation (`~/.config/file-warden/config.toml` or `FILE_WARDEN_CONFIG`).
- Full test suite (`pytest`, `pytest-cov`, Typer `CliRunner`), `ruff`, `mypy --strict`, `pre-commit`, Docker support, and GitHub Actions CI matrix (Python 3.10–3.13).
