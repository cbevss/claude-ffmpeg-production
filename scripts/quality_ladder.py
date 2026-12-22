#!/usr/bin/env python3
"""Encode a reference at several CRF values and measure size and quality for each.

Both inputs of the metric filter are re-stamped by frame number. Without this a
Matroska reference (millisecond timestamps) is compared against the wrong frames
and scores collapse even though the encode is fine.

    python quality_ladder.py --input master.mov --codec libx264 --crf 18,23,28
    python quality_ladder.py --input master.mov --codec libsvtav1 --crf 26,34,42 --metric vmaf --json ladder.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ffutil  # noqa: E402
import medialib as ml  # noqa: E402

CODECS = {
    "libx264": ["-preset", "slow"],
    "libx265": ["-preset", "medium", "-x265-params", "log-level=error"],
    "libsvtav1": ["-preset", "6"],
}
SCORE = {"ssim": r"All:([0-9.]+)", "psnr": r"average:([0-9.]+|inf)", "vmaf": r"VMAF score: ([0-9.]+)"}
FILTER = {"ssim": "ssim", "psnr": "psnr", "vmaf": "libvmaf=n_threads=4"}


def parse_crfs(text: str) -> list[int]:
    values = sorted({int(v) for v in text.split(",") if v.strip()})
    if not values or not all(0 <= v <= 63 for v in values):
        raise ValueError("--crf needs comma-separated integers from 0 to 63")
    return values


def metric_graph(metric: str, rate: str, pix_fmt: str) -> str:
    """Filtergraph pairing frame N of the distorted input with frame N of the reference."""
    align = f"settb=1/({rate}),setpts=N,format={pix_fmt}"
    return f"[0:v]{align}[a];[1:v]{align}[b];[a][b]{FILTER[metric]}"


def measure(ffmpeg: str, distorted: Path, reference: Path, metric: str, rate: str, pix_fmt: str) -> float:
    done = ffutil.run([ffmpeg, "-hide_banner", "-nostdin", "-i", str(distorted), "-i", str(reference),
                       "-lavfi", metric_graph(metric, rate, pix_fmt), "-f", "null", "-"])
    found = re.findall(SCORE[metric], done.stderr)
    if not found:
        raise ffutil.ToolError(f"no {metric} score in FFmpeg output")
    return float(found[-1])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", type=Path, required=True, help="reference file (use a mezzanine, not a delivery copy)")
    p.add_argument("--codec", choices=sorted(CODECS), default="libx264")
    p.add_argument("--crf", default="18,23,28")
    p.add_argument("--metric", choices=sorted(SCORE), default="ssim")
    p.add_argument("--pix-fmt", default="yuv420p")
    p.add_argument("--json", type=Path)
    p.add_argument("--keep", type=Path, help="folder in which to keep the trial encodes")
    p.add_argument("--ffmpeg")
    p.add_argument("--ffprobe")
    args = p.parse_args(argv)
    try:
        crfs = parse_crfs(args.crf)
        if args.codec != "libsvtav1" and crfs[-1] > 51:
            raise ValueError(f"{args.codec} accepts CRF 0 to 51")
        ffmpeg = ffutil.find_tool("ffmpeg", args.ffmpeg)
        info = ffutil.probe(args.input, ffutil.find_tool("ffprobe", args.ffprobe))
        video = ffutil.video_stream(info)
        if video is None:
            raise ffutil.ToolError("input has no video stream")
        rate = ml.rate_text(ml.parse_rate(video["r_frame_rate"]))
        if args.metric == "vmaf" and "libvmaf" not in ffutil.run([ffmpeg, "-hide_banner", "-filters"]).stdout:
            raise ffutil.ToolError("this FFmpeg build has no libvmaf; use --metric ssim")
        duration = float(info["format"]["duration"])
        rows = []
        with tempfile.TemporaryDirectory() as work:
            folder = args.keep or Path(work)
            folder.mkdir(parents=True, exist_ok=True)
            # One converted reference so every trial and every score sees identical source pixels.
            reference = Path(work) / "reference.mkv"
            ffutil.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-i", str(args.input), "-map", "0:v:0",
                        "-vf", f"format={args.pix_fmt}", "-c:v", "ffv1", str(reference)])
            for crf in crfs:
                out = folder / f"{args.codec}_crf{crf}.mp4"
                ffutil.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-i", str(reference), *(["-c:v", args.codec]),
                            *CODECS[args.codec], "-crf", str(crf), str(out)])
                size = out.stat().st_size
                rows.append({"crf": crf, "bytes": size, "kbps": round(size * 8 / duration / 1000),
                             args.metric: round(measure(ffmpeg, out, reference, args.metric, rate, args.pix_fmt), 5)})
        print(f"{'crf':>4} {'kbit/s':>9} {args.metric:>9}")
        for row in rows:
            print(f"{row['crf']:>4} {row['kbps']:>9} {row[args.metric]:>9}")
        if args.json:
            args.json.parent.mkdir(parents=True, exist_ok=True)
            report = {"input": args.input.name, "codec": args.codec, "metric": args.metric, "rows": rows}
            args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return 0
    except (ffutil.ToolError, ValueError, KeyError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
