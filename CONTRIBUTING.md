# Contributing to `File-warden`

Thank you for your interest in contributing to `File-warden`!

## Development Setup

```bash
git clone https://github.com/vipin-dev3/File-warden.git
cd File-warden
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pre-commit install
```

## Architecture Guidelines

- Keep `src/file_warden/cli.py` thin: CLI commands parse arguments, invoke core/config helpers, and render Rich tables/panels.
- Keep `src/file_warden/core/` UI-agnostic: never import `typer` or `rich` inside `core/`.
- Use `pathlib.Path` for path operations and the standard `logging` module (never `print()`) for operational/diagnostic logs.
- Raise domain exceptions from `file_warden.errors` rather than letting raw tracebacks escape.

## Regenerating Demo Visuals

When CLI output changes, regenerate `docs/assets/` using the tracked script:

```bash
pip install -e ".[docs]"
python docs/generate_assets.py --print-outputs
```

## Quality Checks

Run all checks locally before opening a pull request:

```bash
ruff check src tests docs
ruff format --check src tests docs
mypy src tests
pytest --cov=file_warden --cov-report=term-missing
```

All PRs must pass `ruff`, `mypy --strict`, and maintain at least 85% test coverage.
