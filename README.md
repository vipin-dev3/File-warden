# File-warden

[![CI](https://github.com/vipin-dev3/File-warden/actions/workflows/ci.yml/badge.svg)](https://github.com/vipin-dev3/File-warden/actions/workflows/ci.yml)
[![Version](https://img.shields.io/github/v/tag/vipin-dev3/File-warden?label=version)](https://github.com/vipin-dev3/File-warden/tags)
[![Python 3.10–3.13](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue.svg)](https://www.python.org/downloads/)
[![Typed: mypy strict](https://img.shields.io/badge/mypy-strict-blue.svg)](https://mypy-lang.org/)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

> **A safety-first Python CLI that scans directories, eliminates duplicate files via a 3-stage hash pipeline, and organizes messy folders with dry-run previews and one-command undo.**

![File-warden Demo](docs/assets/demo.gif)

---

## 1. What Does It Do?

Developer `Downloads`, asset dumps, and scratch directories accumulate gigabytes of redundant installers, duplicate archives, and unsorted files. Cleaning them up with ad-hoc shell scripts is risky—one bad `rm` or `mv` can overwrite files or follow a symlink loop.

**File-warden** gives you a single, predictable, installable CLI (`file-warden` or `python -m file_warden`) with three core workflows:

- **Inspect (`scan`)**: Summarizes file/folder counts, total disk usage, extension breakdown, and top-$N$ largest files while safely breaking symlink loops and reporting unreadable paths as warnings.
- **Deduplicate (`dupes`)**: Finds exact byte-for-byte duplicates fast using size grouping, partial head+tail hashing, and full streaming SHA-256—with `--dry-run`, `--move-to`, `--delete`, `--keep`, and confirmation prompts.
- **Organize & Rollback (`organize`)**: Sorts files by `type`, `date` (`YYYY/MM`), `ext`, or `custom` TOML rules with collision-safe renaming and an atomic `.file-warden-undo.json` log for `--undo`.

### Key Features

- **Zero-tracebacks UX**: Typed domain exceptions map cleanly to Rich error panels and documented exit codes (`2` bad path/args, `3` permissions, `4` config, `5` undo, `130` user abort).
- **Safety by default**: Every mutating command supports `--dry-run`, requires interactive confirmation unless `--yes` is passed, and never silently overwrites existing files.
- **TOML configuration**: Zero-config out of the box, or customized via `~/.config/file-warden/config.toml` (`FILE_WARDEN_CONFIG` / `--config`) with strict schema validation on load.
- **UI-agnostic core**: All scanning, hashing, duplicate detection, and organizing engines live in `src/file_warden/core/` using `pathlib` and `logging`, independent of Typer or Rich.

---

## 2. How Does It Work?

### Architecture

```mermaid
flowchart LR
    CLI["cli.py (Typer + Rich UI)"] --> Config["config.py (TOML + Schema Validation)"]
    CLI --> Scanner["core/scanner.py (os.scandir + Loop Guard)"]
    CLI --> Dupes["core/duplicates.py"]
    CLI --> Org["core/organizer.py"]

    Scanner -->|"FileEntry stream"| Dupes
    Scanner -->|"FileEntry stream"| Org

    subgraph Pipeline["3-Stage Duplicate Funnel"]
        direction TB
        S1["1. Group by Byte Size"] -->|"Discard unique sizes"| S2["2. Partial Hash (Size + Head 4KiB + Tail 4KiB)"]
        S2 -->|"Discard unique fingerprints"| S3["3. Full Streaming SHA-256 (64KiB chunks)"]
    end

    Dupes --> Hasher["core/hasher.py"]
    Hasher --> Pipeline
    Org --> UndoLog[".file-warden-undo.json (Atomic Rollback)"]
```

### Why the 3-Stage Duplicate Pipeline Is Fast

Hashing every file in a directory tree with full SHA-256 is I/O-bound and wastes time on unique files:

1. **Size grouping**: Files with a unique byte size cannot have duplicates and are discarded without reading a single byte of content.
2. **Partial hash (`partial_hash`)**: Size-colliding files are fingerprinted using their 8-byte size plus the first 4 KiB and last 4 KiB. Most near-matches differ in headers or footers and are eliminated in `O(1)` disk reads.
3. **Full SHA-256 (`full_hash`)**: Only files matching both byte size and partial hash are streamed in 64 KiB chunks to confirm exact identity before reporting or cleanup.

---

## 3. How Do I Run It?

### Quick Start (< 60 Seconds)

```bash
pipx install git+https://github.com/vipin-dev3/File-warden.git
file-warden --version
file-warden scan ./downloads
file-warden dupes ./downloads --move-to ./downloads/_dupes --dry-run
file-warden organize ./downloads --by type --dry-run
```

### Installation Options

#### Using `pipx` (recommended for global CLI usage)

```bash
# Directly from GitHub (works immediately)
pipx install git+https://github.com/vipin-dev3/File-warden.git

# From PyPI (once published)
pipx install file-warden
```

#### Using `pip`

```bash
pip install git+https://github.com/vipin-dev3/File-warden.git
```

#### From Source (Development)

```bash
git clone https://github.com/vipin-dev3/File-warden.git
cd File-warden
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Both invocation forms work identically:

```bash
file-warden scan ./downloads
python -m file_warden scan ./downloads
```

#### Using Docker (Mount a Local Folder)

Build the multi-stage image and mount any local directory onto `/data`:

```bash
docker build -t file-warden:latest .

# Read-only scan
docker run --rm -v "${PWD}/downloads:/data:ro" file-warden:latest scan /data --top 5

# Preview organizing (use read-write mount when running without --dry-run)
docker run --rm -v "${PWD}/downloads:/data" file-warden:latest organize /data --by type --dry-run
```

---

### Command Reference

| Command | Purpose | Key Options |
| --- | --- | --- |
| `file-warden scan <path>` | File counts, total size, extensions, top-$N$ largest files | `--top`, `--hidden/--no-hidden`, `--follow-symlinks` |
| `file-warden dupes <path>` | Find & clean duplicates via 3-stage hashing | `--min-size`, `--delete`, `--move-to`, `--keep`, `--dry-run`, `--yes` |
| `file-warden organize <path>` | Sort files into folders or undo last organize run | `--by [type\|date\|ext\|custom]`, `--recursive`, `--dry-run`, `--undo`, `--yes` |
| `file-warden config init` | Create default TOML config file | `--force` |
| `file-warden config show` | Print resolved effective configuration | *(uses global `--config` / `FILE_WARDEN_CONFIG`)* |

**Global flags** (placed before the subcommand): `--verbose` (`-v`), `--quiet` (`-q`), `--config PATH` (`-c PATH`), `--version` (`-V`).

---

### Sample Usage & Verbatim Command Output

All outputs below and all screenshots in [docs/assets/](docs/assets/) are captured directly by [docs/generate_assets.py](docs/generate_assets.py).

#### `scan`

```text
$ file-warden scan ./downloads --top 5
┌───────────────────────────────── Scan Summary ──────────────────────────────────┐
│ Directory:    C:\Users\avata\AppData\Local\Temp\file-warden-demo-fh_ddll0\down… │
│ Files:        6                                                                 │
│ Directories:  1                                                                 │
│ Total Size:   22.08 KiB                                                         │
│ Symlinks:     0                                                                 │
│ Elapsed:      0.004s                                                            │
└─────────────────────────────────────────────────────────────────────────────────┘
           Top 5 Largest Files           
┌───┬──────────┬────────────────────────┐
│ # │     Size │ Path                   │
├───┼──────────┼────────────────────────┤
│ 1 │ 8.01 KiB │ sub\report_q4_copy.pdf │
│ 2 │ 8.01 KiB │ report_q4.pdf          │
│ 3 │ 4.01 KiB │ diagram.png            │
│ 4 │ 2.00 KiB │ archive.zip            │
│ 5 │     28 B │ app.py                 │
└───┴──────────┴────────────────────────┘
 Breakdown by Extension (Top 10)  
┌───────────┬───────┬────────────┐
│ Extension │ Files │ Total Size │
├───────────┼───────┼────────────┤
│ .pdf      │     2 │  16.02 KiB │
│ .png      │     1 │   4.01 KiB │
│ .zip      │     1 │   2.00 KiB │
│ .py       │     1 │       28 B │
│ .txt      │     1 │       19 B │
└───────────┴───────┴────────────┘
```

![scan command screenshot](docs/assets/scan.png)

#### `dupes`

```text
$ file-warden dupes ./downloads --move-to ./downloads/_dupes --dry-run
┌──────────────────────────────── Duplicate Scan ─────────────────────────────────┐
│ Directory:                C:\Users\avata\AppData\Local\Temp\file-warden-demo-f… │
│ Files Scanned:            6 (>= 1 B)                                            │
│ Size Candidates:          2                                                     │
│ Partial-Hash Candidates:  2                                                     │
│ Duplicate Groups:         1                                                     │
│ Redundant Files:          1                                                     │
│ Reclaimable Space:        8.01 KiB                                              │
│ Elapsed:                  0.014s                                                │
└─────────────────────────────────────────────────────────────────────────────────┘
                      Duplicate Groups                      
┌───────┬──────────┬──────────────┬────────────────────────┐
│ Group │     Size │ SHA-256      │ Files                  │
├───────┼──────────┼──────────────┼────────────────────────┤
│     1 │ 8.01 KiB │ a8732eb262f4 │ report_q4.pdf          │
│       │          │              │ sub\report_q4_copy.pdf │
└───────┴──────────┴──────────────┴────────────────────────┘
                          Duplicate Cleanup (Dry Run)                           
┌────────┬──────────┬────────────────────────┬─────────────────────────────────┐
│ Action │     Size │ Target                 │ Kept / Destination              │
├────────┼──────────┼────────────────────────┼─────────────────────────────────┤
│ MOVE   │ 8.01 KiB │ sub\report_q4_copy.pdf │ dest: _dupes\report_q4_copy.pdf │
│        │          │                        │ kept: report_q4.pdf             │
└────────┴──────────┴────────────────────────┴─────────────────────────────────┘
Would reclaim 8.01 KiB across 1 file(s).
```

![dupes command screenshot](docs/assets/dupes.png)

#### `organize` & `--undo`

```text
$ file-warden organize ./downloads --by type --dry-run
              Organize Preview (Dry Run)               
┌───────────┬───────────────┬─────────────────────────┐
│ Category  │ Source        │ Destination             │
├───────────┼───────────────┼─────────────────────────┤
│ Code      │ app.py        │ Code\app.py             │
│ Archives  │ archive.zip   │ Archives\archive.zip    │
│ Images    │ diagram.png   │ Images\diagram.png      │
│ Documents │ notes.txt     │ Documents\notes.txt     │
│ Documents │ report_q4.pdf │ Documents\report_q4.pdf │
└───────────┴───────────────┴─────────────────────────┘
Planned 5 file(s).

$ file-warden organize ./downloads --by type --yes
                   Organized (type)                    
┌───────────┬───────────────┬─────────────────────────┐
│ Category  │ Source        │ Destination             │
├───────────┼───────────────┼─────────────────────────┤
│ Code      │ app.py        │ Code\app.py             │
│ Archives  │ archive.zip   │ Archives\archive.zip    │
│ Images    │ diagram.png   │ Images\diagram.png      │
│ Documents │ notes.txt     │ Documents\notes.txt     │
│ Documents │ report_q4.pdf │ Documents\report_q4.pdf │
└───────────┴───────────────┴─────────────────────────┘
Moved 5 file(s).
Undo log saved to 
C:\Users\avata\AppData\Local\Temp\file-warden-demo-fh_ddll0\downloads\.file-warden-
undo.json

$ file-warden organize ./downloads --undo --yes
               Undo Complete               
┌─────────────────────────┬───────────────┐
│ Moved Back From         │ Restored To   │
├─────────────────────────┼───────────────┤
│ Documents\report_q4.pdf │ report_q4.pdf │
│ Documents\notes.txt     │ notes.txt     │
│ Images\diagram.png      │ diagram.png   │
│ Archives\archive.zip    │ archive.zip   │
│ Code\app.py             │ app.py        │
└─────────────────────────┴───────────────┘
Restored 5 file(s); removed 4 empty folder(s).
```

![organize and undo screenshot](docs/assets/organize.png)

#### `config` & Friendly Errors

```text
$ file-warden --config ./file-warden.toml config init
Created configuration file: 
C:\Users\avata\AppData\Local\Temp\file-warden-demo-fh_ddll0\file-warden.toml

$ file-warden --config ./file-warden.toml config show
Config Source: 
C:\Users\avata\AppData\Local\Temp\file-warden-demo-fh_ddll0\file-warden.toml
                              Effective Configuration                              
┌─────────────────────────┬───────────────────────────────────────────────────────┐
│ Section / Key           │ Value                                                 │
├─────────────────────────┼───────────────────────────────────────────────────────┤
│ scan.top_n              │ 10                                                    │
│ scan.include_hidden     │ False                                                 │
│ scan.follow_symlinks    │ False                                                 │
│ scan.ignore_patterns    │ ['.git', '.hg', '.svn', '__pycache__',                │
│                         │ 'node_modules', '.venv', '.file-warden-undo.json']    │
│ dupes.min_size          │ 1                                                     │
│ dupes.keep              │ 'oldest'                                              │
│ dupes.include_hidden    │ False                                                 │
│ organize.default_by     │ 'type'                                                │
│ organize.recursive      │ False                                                 │
│ organize.include_hidden │ False                                                 │
│ organize.type_rules     │ {'Documents': ['.pdf', '.doc', '.docx', '.txt', ...]} │
│ organize.custom_rules   │ []                                                    │
└─────────────────────────┴───────────────────────────────────────────────────────┘

$ file-warden scan ./missing_folder
┌───────────────────── file-warden error ──────────────────────┐
│ Directory does not exist: missing_folder                     │
│ Hint: Check the path spelling or create the directory first. │
└──────────────────────────────────────────────────────────────┘
```

---

### Configuration Reference

Default location: `~/.config/file-warden/config.toml`  
Environment override: `FILE_WARDEN_CONFIG` (see [.env.example](.env.example)) or `--config PATH`.

```toml
[scan]
top_n = 10
include_hidden = false
follow_symlinks = false
ignore_patterns = [".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", ".file-warden-undo.json"]

[dupes]
min_size = 1        # integer bytes or size strings like "10KB", "5MiB"
keep = "oldest"     # oldest | newest | shortest
include_hidden = false

[organize]
default_by = "type" # type | date | ext | custom
recursive = false
include_hidden = false

[organize.type_rules]
Documents = [".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".csv", ".xlsx", ".pptx"]
Images = [".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".heic"]
Archives = [".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar"]

[[organize.custom_rules]]
name = "logs"
destination = "Logs"
extensions = [".log"]
patterns = ["*.log.*"]
```

---

## 4. What Did You Build It With?

| Dependency / Tool | Role | Why It Was Chosen |
| --- | --- | --- |
| **Typer** (`typer`) | CLI framework | Type-hint-driven subcommands, clean `--help` generation, enum validation, and `CliRunner` testability |
| **Rich** (`rich`) | Terminal UI | Crisp tables, summary panels, progress bars, and readable error panels without custom ANSI code |
| **pathlib** (stdlib) | Path handling | Cross-platform path manipulation across Linux, macOS, and Windows |
| **tomllib / tomli** | Config parsing | Uses Python 3.11+ stdlib `tomllib` with `tomli` backport automatically enabled on Python 3.10 |
| **pytest + pytest-cov** | Test suite | Concise `tmp_path` filesystem fixtures, parameterized validation tests, and branch coverage enforcement (`>= 85%`) |
| **ruff** | Linter & formatter | Fast unified replacement for flake8/isort/black targeting Python 3.10+ |
| **mypy (`--strict`)** | Static type checker | Catches subtle type bugs early across `src/` and `tests/` |
| **pip-audit** (CI) | Security audit | Scans Python dependencies for known vulnerabilities on every push and PR |

Runtime bounds are defined in [pyproject.toml](pyproject.toml) and exact pinned dev dependencies are recorded in [requirements-dev.txt](requirements-dev.txt).

### Tests & Coverage

Run the full test suite and branch coverage report locally:

```bash
pytest --cov=file_warden --cov-report=term-missing
```

All 66 tests pass locally and in CI across Linux, macOS, and Windows with **94%+ branch coverage** (enforced at `fail_under = 85` in [pyproject.toml](pyproject.toml)).

---

## Folder Structure

```text
File-warden/
├── .github/
│   ├── dependabot.yml           # Automated weekly updates for pip, Actions, and Docker
│   ├── ISSUE_TEMPLATE/          # Bug report and feature request YAML forms
│   ├── pull_request_template.md # PR quality checklist
│   └── workflows/
│       ├── ci.yml               # Linux/macOS/Windows tests, lint, mypy, pip-audit, Docker
│       └── release.yml          # Tag-triggered build, GitHub Release, and PyPI publish
├── docs/
│   ├── assets/                  # Terminal screenshots and demo.gif
│   └── generate_assets.py       # Reproducible script to rebuild docs/assets/
├── src/file_warden/
│   ├── __init__.py              # Package version metadata
│   ├── __main__.py              # Enables `python -m file_warden`
│   ├── cli.py                   # Thin Typer CLI + Rich presentation layer
│   ├── config.py                # TOML loader, validator, and init/show helpers
│   ├── errors.py                # Custom exception hierarchy and exit codes
│   ├── models.py                # Frozen dataclasses, enums, and ProgressCallback
│   ├── utils.py                 # Logging setup, size parsing/formatting, safe paths
│   └── core/
│       ├── scanner.py           # Iterative directory traversal + symlink loop protection
│       ├── hasher.py            # Streaming partial & full SHA-256 hashing
│       ├── duplicates.py        # 3-stage duplicate finder + delete/move resolution
│       └── organizer.py         # Rule-based folder sorting + .file-warden-undo.json
├── tests/                       # Mirrors src/file_warden/ (unit, edge-case, CliRunner)
├── .dockerignore
├── .editorconfig
├── .env.example                 # Documents FILE_WARDEN_CONFIG override
├── .gitignore
├── .pre-commit-config.yaml
├── CHANGELOG.md
├── CONTRIBUTING.md
├── Dockerfile                   # Multi-stage non-root image
├── LICENSE                      # MIT License
├── Makefile                     # Common dev/test/lint/build targets
├── pyproject.toml               # PEP 621 metadata, scripts, ruff/mypy/pytest config
├── README.md
└── requirements-dev.txt         # Pinned development dependencies (Python 3.10–3.14)
```

---

## Roadmap

- [ ] Machine-readable `--format json` output for `scan` and `dupes`
- [ ] Optional `blake3` hashing backend for multi-gigabyte media collections
- [ ] Multi-run undo history stack instead of single-run `.file-warden-undo.json`
- [ ] Watch mode (`file-warden watch <path>`) for continuous folder organization

---

## Contributing, Security & License

- **Contributing**: See [CONTRIBUTING.md](CONTRIBUTING.md) for local setup, quality checks, and regenerating demo visuals.
- **Security**: Report vulnerabilities privately per [SECURITY.md](SECURITY.md).
- **License**: Released under the [MIT License](LICENSE).
