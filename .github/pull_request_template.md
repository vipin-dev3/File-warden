## Summary

Describe what this pull request changes and why.

## Related Issue

Closes #(issue)

## Checklist

- [ ] Code stays cleanly layered (`cli.py` thin, `core/` UI-agnostic, `logging` instead of `print()`)
- [ ] Added or updated unit / `CliRunner` tests in `tests/`
- [ ] Ran `ruff check src tests` and `ruff format --check src tests`
- [ ] Ran `mypy src tests` (`--strict`)
- [ ] Ran `pytest --cov=file_warden --cov-report=term-missing` (>= 85% coverage)
- [ ] Updated `README.md` or `CHANGELOG.md` if user-facing behavior changed
