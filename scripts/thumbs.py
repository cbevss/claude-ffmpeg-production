#!/usr/bin/env python3
"""Extract thumbnails and contact sheets with correct colour.

    python thumbs.py cut.mp4 --output poster.jpg                  # representative frame
    python thumbs.py cut.mp4 --output poster.png --at 3.2         # a chosen time
    python thumbs.py cut.mp4 --output sheet.jpg --sheet 4x3       # evenly spaced, time-labelled

Each sheet cell is taken from the middle of its share of the programme, so fades at
the ends are not sampled. Untagged HD is converted as BT.709, not FFmpeg's BT.601 default.
"""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ffutil  # noqa: E402
import medialib as ml  # noqa: E402


def sheet_times(duration: float, count: int) -> list[float]:
    """Midpoints of `count` equal slices of the programme."""
    if duration <= 0 or count < 1:
        raise ValueError("duration and cell count must be positive")
    return [round(duration * (i + 0.5) / count, 3) for i in range(count)]


def timecode(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    minutes, millis = divmod(millis, 60_000)
    return f"{minutes:02d}:{millis // 1000:02d}.{millis % 1000:03d}"


def parse_grid(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)x(\d+)", text)
    if not match or not all(1 <= int(v) <= 12 for v in match.groups()):
        raise ValueError(f"grid must be COLUMNSxROWS from 1x1 to 12x12, got {text!r}")
    return int(match.group(1)), int(match.group(2))


def rgb_filter(video: dict, width: int | None) -> str:
    """Scale to square pixels and convert YUV to RGB with the right matrix."""
    size = f"w={width}:h=trunc(ow/dar/2)*2" if width else "w=trunc(iw*sar/2)*2:h=ih"
    args = [size, "flags=lanczos+accurate_rnd+full_chroma_int"]
    if not ml.is_rgb(video.get("pix_fmt", "yuv420p")):
        matrix = video.get("color_space")
        if matrix in ml.MATRIX_NAMES:
            args.append(f"in_color_matrix={ml.MATRIX_NAMES[matrix]}")
        else:
            hd = video.get("width", 0) >= 1280 or video.get("height", 0) > 576
            args.append(f"in_color_matrix={'bt709' if hd else 'smpte170m'}")
    return "scale=" + ":".join(args) + ",format=rgb24,setsar=1"


def grab(ffmpeg: str, source: Path, time: float, filters: str, out: Path, quality: int = 3) -> None:
    codec = []
    if out.suffix.lower() in (".jpg", ".jpeg"):
        codec = ["-q:v", str(quality)]
    elif out.suffix.lower() == ".webp":
        codec = ["-c:v", "libwebp", "-quality", "85"]
    ffutil.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", f"{time:.3f}", "-i", str(source),
                "-map", "0:v:0", "-vf", filters, "-frames:v", "1", "-update", "1", *codec, str(out)])
    if not out.is_file():
        raise ffutil.ToolError(f"no frame at {time:.3f}s; is the time beyond the end of the picture?")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("input", type=Path)
    p.add_argument("--output", type=Path, required=True, help=".png, .jpg or .webp")
    p.add_argument("--at", type=float, help="time in seconds for a single frame")
    p.add_argument("--sheet", help="contact sheet grid such as 4x3")
    p.add_argument("--width", type=int, help="thumbnail or cell width (default: source width, 320 for sheets)")
    p.add_argument("--no-labels", action="store_true", help="omit time labels on the sheet")
    p.add_argument("--font", type=Path, help="font file for labels (default: FFmpeg's default font)")
    p.add_argument("--ffmpeg")
    p.add_argument("--ffprobe")
    args = p.parse_args(argv)
    try:
        ffmpeg = ffutil.find_tool("ffmpeg", args.ffmpeg)
        info = ffutil.probe(args.input, ffutil.find_tool("ffprobe", args.ffprobe))
        video = ffutil.video_stream(info)
        if video is None:
            raise ffutil.ToolError("input has no video stream")
        duration = float(info["format"].get("duration", 0))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if args.sheet:
            columns, rows = parse_grid(args.sheet)
            times = sheet_times(duration, columns * rows)
            base = rgb_filter(video, args.width or 320)
            with tempfile.TemporaryDirectory() as work:
                for number, time in enumerate(times):
                    filters = base
                    if not args.no_labels:
                        label = timecode(time).replace(":", r"\:")
                        font = ""
                        if args.font:
                            escaped = args.font.resolve().as_posix().replace(":", r"\:")
                            font = f":fontfile='{escaped}'"
                        filters += (f",drawtext=text='{label}':x=6:y=h-th-6:fontsize=h/12:fontcolor=white"
                                    f":box=1:boxcolor=black@0.6:boxborderw=4{font}")
                    grab(ffmpeg, args.input, time, filters, Path(work) / f"cell_{number:03d}.png")
                codec = ["-q:v", "3"] if args.output.suffix.lower() in (".jpg", ".jpeg") else []
                ffutil.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-framerate", "1",
                            "-i", str(Path(work) / "cell_%03d.png"),
                            "-vf", f"tile={columns}x{rows}:padding=4:margin=4:color=0x202020",
                            "-frames:v", "1", "-update", "1", *codec, str(args.output)])
        elif args.at is not None:
            grab(ffmpeg, args.input, args.at, rgb_filter(video, args.width), args.output)
        else:
            # thumbnail picks the frame closest to the average histogram of each batch;
            # sampling the middle 80 % avoids black leaders and end cards.
            start, length = duration * 0.1, max(duration * 0.8, 0.1)
            filters = f"thumbnail=n=300,{rgb_filter(video, args.width)}"
            codec = ["-q:v", "3"] if args.output.suffix.lower() in (".jpg", ".jpeg") else []
            ffutil.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
                        "-i", str(args.input), "-map", "0:v:0", "-vf", filters, "-frames:v", "1", "-update", "1",
                        *codec, str(args.output)])
        print(f"wrote {args.output}")
        return 0
    except (ffutil.ToolError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
