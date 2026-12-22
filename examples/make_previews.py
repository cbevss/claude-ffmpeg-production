#!/usr/bin/env python3
"""Rebuild the images in assets/previews from this repository's own scripts.

    python examples/make_previews.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "examples"))
import ffutil  # noqa: E402
import make_sources  # noqa: E402

PREVIEWS = ROOT / "assets" / "previews"
SWATCHES = ("0x00FF00", "0xFF0000", "0x2E7D32", "0xC86432", "0x6A1B9A", "0x00ACC1")


def tool(name: str, *args: str) -> str:
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / name), *args], capture_output=True, text=True,
                          encoding="utf-8")
    if done.returncode:
        raise ffutil.ToolError(f"{name} failed: {done.stderr or done.stdout}")
    return done.stdout


def escape(path: Path) -> str:
    return path.as_posix().replace(":", r"\:")


def matrix_mismatch(ffmpeg: str, work: Path) -> None:
    """The same untagged file: decoded with the matrix it was written with, and with the other one."""
    swatches = work / "swatches.png"
    inputs = []
    for colour in SWATCHES:
        inputs += ["-f", "lavfi", "-i", f"color=c={colour}:s=160x110,format=rgb24"]
    ffutil.run([ffmpeg, "-v", "error", "-y", *inputs, "-filter_complex", f"hstack=inputs={len(SWATCHES)}",
                "-frames:v", "1", str(swatches)])
    # FFmpeg's default RGB to YUV conversion: BT.601 matrix, nothing tagged.
    untagged = work / "untagged.mkv"
    ffutil.run([ffmpeg, "-v", "error", "-y", "-i", str(swatches), "-vf", "format=yuv444p", "-c:v", "ffv1",
                str(untagged)])
    rows = []
    for matrix, label in (("smpte170m", "as intended"), ("bt709", "read as BT.709")):
        row = work / f"{matrix}.png"
        ffutil.run([ffmpeg, "-v", "error", "-y", "-i", str(untagged), "-vf",
                    f"scale=in_color_matrix={matrix},format=rgb24,pad=iw:ih+34:0:34:color=0x101010,"
                    f"drawtext=text='Untagged file {label}':x=10:y=8:fontsize=20:fontcolor=white",
                    "-frames:v", "1", "-update", "1", str(row)])
        rows += ["-i", str(row)]
    ffutil.run([ffmpeg, "-v", "error", "-y", *rows, "-filter_complex", "vstack", "-frames:v", "1",
                "-update", "1", str(PREVIEWS / "matrix-mismatch.png")])


def text_image(ffmpeg: str, text: str, output: Path, work: Path) -> None:
    source = work / "report.txt"
    source.write_text(text, encoding="utf-8", newline="\n")
    lines = text.rstrip("\n").split("\n")
    height = 24 * len(lines) + 32
    ffutil.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x111418:s=960x{height}",
                "-vf", f"drawtext=textfile='{escape(source)}':expansion=none:x=14:y=12:fontsize=15:"
                       "line_spacing=7:fontcolor=0xE6E6E6", "-frames:v", "1", "-update", "1", str(output)])


def main() -> int:
    ffmpeg = ffutil.find_tool("ffmpeg")
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        make_sources.build(work, 1280, 720)
        shutil.copy(ROOT / "templates" / "spec-social-vertical.json", work / "spec.json")
        out = work / "vertical.mp4"
        tool("encode.py", "--preset", "social-h264", "--input", str(work / "master.mov"), "--output", str(out),
             "--size", "1080x1920", "--pad-color", "0x0B1020", "--loudness", "-16")
        tool("thumbs.py", str(work / "master.mov"), "--output", str(PREVIEWS / "contact-sheet.jpg"),
             "--sheet", "4x2", "--width", "232")
        report = tool("verify_output.py", str(out), "--spec", str(work / "spec.json"))
        text_image(ffmpeg, "$ python scripts/verify_output.py vertical.mp4 --spec spec-social-vertical.json\n"
                   + report, PREVIEWS / "verify-report.png", work)
        matrix_mismatch(ffmpeg, work)
    for path in sorted(PREVIEWS.iterdir()):
        print(f"{path.relative_to(ROOT).as_posix()}  {path.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
