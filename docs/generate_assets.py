"""Regenerate terminal screenshots and demo GIF in ``docs/assets/`` from real CLI runs.

Usage:
    pip install -e ".[docs]"
    python docs/generate_assets.py [--print-outputs]
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import cast

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "docs" / "assets"

_FONT_CANDIDATES_REGULAR = (
    r"C:\Windows\Fonts\consola.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/System/Library/Fonts/Menlo.ttc",
)
_FONT_CANDIDATES_BOLD = (
    r"C:\Windows\Fonts\consolab.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/System/Library/Fonts/Menlo.ttc",
)


def _load_font(
    candidates: tuple[str, ...], size: int
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


FONT_REGULAR = _load_font(_FONT_CANDIDATES_REGULAR, 15)
FONT_BOLD = _load_font(_FONT_CANDIDATES_BOLD, 15)
FONT_TITLE = _load_font(_FONT_CANDIDATES_BOLD, 13)


def _setup_sample(root: Path) -> Path:
    dl = root / "downloads"
    (dl / "sub").mkdir(parents=True)
    (dl / "report_q4.pdf").write_bytes(b"%PDF-1.4\n" + bytes(i % 256 for i in range(8192)))
    (dl / "sub" / "report_q4_copy.pdf").write_bytes(
        b"%PDF-1.4\n" + bytes(i % 256 for i in range(8192))
    )
    (dl / "diagram.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x42" * 4096)
    (dl / "archive.zip").write_bytes(b"PK\x03\x04" + b"Z" * 2048)
    (dl / "app.py").write_text("print('hello file-warden')\n", encoding="utf-8")
    (dl / "notes.txt").write_text("release checklist\n", encoding="utf-8")
    return dl


def _run_cli(args: list[str], cwd: Path, python_exe: str) -> tuple[int, str]:
    env = os.environ.copy()
    env["COLUMNS"] = "84"
    env["NO_COLOR"] = "1"
    env["TERM"] = "dumb"
    proc = subprocess.run(
        [python_exe, "-m", "file_warden", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip("\r\n")


def _line_color(line: str) -> tuple[int, int, int]:
    stripped = line.lstrip()
    if stripped.startswith("$ "):
        return (125, 211, 252)
    if stripped.startswith(("┌", "├", "└", "│", "─")):
        if "file-warden error" in line:
            return (248, 113, 113)
        return (148, 163, 184)
    if any(k in line for k in ("Reclaimed", "Moved", "Restored", "Created configuration")):
        return (74, 222, 128)
    if "Dry Run" in line or "Would reclaim" in line or "Planned" in line:
        return (250, 204, 21)
    if "Directory does not exist" in line or "Hint:" in line:
        return (248, 113, 113)
    return (226, 232, 240)


def render_terminal_frame(
    title: str,
    lines: list[str],
    *,
    width: int = 860,
    min_lines: int = 24,
) -> Image.Image:
    """Render a dark terminal frame with macOS-style window chrome."""
    pad_x = 22
    top_bar = 38
    line_h = 21
    total_lines = max(len(lines), min_lines)
    height = top_bar + 16 + total_lines * line_h + 18

    img = Image.new("RGB", (width, height), (15, 23, 42))
    draw = ImageDraw.Draw(img)

    draw.rectangle([0, 0, width, top_bar], fill=(30, 41, 59))
    draw.ellipse([16, 13, 28, 25], fill=(239, 68, 68))
    draw.ellipse([36, 13, 48, 25], fill=(234, 179, 8))
    draw.ellipse([56, 13, 68, 25], fill=(34, 197, 94))
    draw.text((88, 11), title, font=FONT_TITLE, fill=(203, 213, 225))

    y = top_bar + 14
    for raw_line in lines:
        line = raw_line.replace("\t", "    ")
        if len(line) > 96:
            line = line[:93] + "..."
        font = FONT_BOLD if line.lstrip().startswith("$ ") else FONT_REGULAR
        draw.text((pad_x, y), line, font=font, fill=_line_color(line))
        y += line_h

    return img


def generate_assets(*, python_exe: str = sys.executable, print_outputs: bool = False) -> None:
    """Run real CLI commands in a temp directory and render PNGs + demo GIF."""
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="file-warden-demo-") as tmp:
        demo_root = Path(tmp)
        _setup_sample(demo_root)

        commands: list[tuple[str, list[str]]] = [
            ("version", ["--version"]),
            ("scan", ["scan", "./downloads", "--top", "5"]),
            ("dupes_dry", ["dupes", "./downloads", "--move-to", "./downloads/_dupes", "--dry-run"]),
            ("organize_dry", ["organize", "./downloads", "--by", "type", "--dry-run"]),
            ("organize_yes", ["organize", "./downloads", "--by", "type", "--yes"]),
            ("organize_undo", ["organize", "./downloads", "--undo", "--yes"]),
            ("config_init", ["--config", "./file-warden.toml", "config", "init"]),
            ("config_show", ["--config", "./file-warden.toml", "config", "show"]),
            ("scan_error", ["scan", "./missing_folder"]),
        ]

        captured: dict[str, dict[str, object]] = {}
        for key, args in commands:
            code, text = _run_cli(args, demo_root, python_exe)
            captured[key] = {
                "cmd": "file-warden " + " ".join(args),
                "exit_code": code,
                "output": text,
            }
            if print_outputs:
                print(f"=== {key} (exit={code}) ===")
                print(f"$ file-warden {' '.join(args)}")
                print(text)
                print()

        scan_lines = [
            f"$ {captured['scan']['cmd']}",
            "",
            *cast(str, captured["scan"]["output"]).splitlines(),
        ]
        render_terminal_frame("file-warden — scan", scan_lines, min_lines=20).save(
            ASSETS_DIR / "scan.png"
        )

        dupes_lines = [
            f"$ {captured['dupes_dry']['cmd']}",
            "",
            *cast(str, captured["dupes_dry"]["output"]).splitlines(),
        ]
        render_terminal_frame("file-warden — dupes (--dry-run)", dupes_lines, min_lines=20).save(
            ASSETS_DIR / "dupes.png"
        )

        org_lines = [
            f"$ {captured['organize_dry']['cmd']}",
            "",
            *cast(str, captured["organize_dry"]["output"]).splitlines(),
            "",
            f"$ {captured['organize_undo']['cmd']}",
            "",
            *cast(str, captured["organize_undo"]["output"]).splitlines(),
        ]
        render_terminal_frame("file-warden — organize & undo", org_lines, min_lines=24).save(
            ASSETS_DIR / "organize.png"
        )

        scenes = [
            (
                cast(str, captured["scan"]["cmd"]),
                cast(str, captured["scan"]["output"]).splitlines(),
            ),
            (
                cast(str, captured["dupes_dry"]["cmd"]),
                cast(str, captured["dupes_dry"]["output"]).splitlines(),
            ),
            (
                cast(str, captured["organize_yes"]["cmd"]),
                cast(str, captured["organize_yes"]["output"]).splitlines(),
            ),
            (
                cast(str, captured["organize_undo"]["cmd"]),
                cast(str, captured["organize_undo"]["output"]).splitlines(),
            ),
        ]
        frames: list[Image.Image] = []
        durations: list[int] = []
        fixed_lines = 29

        for cmd_str, out_lines in scenes:
            for step in range(4, len(cmd_str) + 1, 5):
                frames.append(
                    render_terminal_frame(
                        "File-warden Demo", [f"$ {cmd_str[:step]}_"], min_lines=fixed_lines
                    )
                )
                durations.append(75)
            frames.append(
                render_terminal_frame("File-warden Demo", [f"$ {cmd_str}"], min_lines=fixed_lines)
            )
            durations.append(300)
            clipped = out_lines[: fixed_lines - 2]
            frames.append(
                render_terminal_frame(
                    "File-warden Demo", [f"$ {cmd_str}", "", *clipped], min_lines=fixed_lines
                )
            )
            durations.append(2400)

        frames[0].save(
            ASSETS_DIR / "demo.gif",
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            loop=0,
            optimize=True,
        )


def main() -> None:
    """CLI entry point for regenerating documentation visual assets."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--python", default=sys.executable, help="Python interpreter with file_warden"
    )
    parser.add_argument("--print-outputs", action="store_true", help="Print captured outputs")
    args = parser.parse_args()
    generate_assets(python_exe=args.python, print_outputs=args.print_outputs)


if __name__ == "__main__":
    main()
