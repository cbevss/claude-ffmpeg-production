#!/usr/bin/env python3
"""Inspect media with ffprobe and print one normalised JSON summary.

The summary has the same keys whatever the container, exact frame rates as
"num/den" strings, colour tags (null when untagged), MP4 faststart and edit-list
state, and a list of warnings about things that commonly break delivery.

    python probe.py master.mov
    python probe.py clip.mp4 --timing --decode --loudness --output clip.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ffutil  # noqa: E402
import medialib as ml  # noqa: E402

MP4_LIKE = (".mp4", ".mov", ".m4v", ".m4a")


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _rate(value):
    if not value or value in ("0/0", "N/A"):
        return None
    return ml.rate_text(ml.parse_rate(value))


def _tag(value):
    return None if value in ml.UNTAGGED else value


def summarise_video(stream: dict) -> dict:
    pix = stream.get("pix_fmt")
    sar = stream.get("sample_aspect_ratio")
    return {
        "index": stream.get("index"), "codec": stream.get("codec_name"), "profile": stream.get("profile"),
        "level": stream.get("level"), "codec_tag": stream.get("codec_tag_string"),
        "width": stream.get("width"), "height": stream.get("height"),
        "sar": None if sar in (None, "0:1", "N/A") else sar, "rotation": ffutil.rotation_of(stream),
        "pix_fmt": pix, "bit_depth": ml.bit_depth(pix) if pix else None,
        "alpha": bool(pix and ml.has_alpha(pix)) or stream.get("tags", {}).get("alpha_mode") == "1",
        "fps": _rate(stream.get("r_frame_rate")), "average_fps": _rate(stream.get("avg_frame_rate")),
        "frames": _int(stream.get("nb_frames")), "duration_s": _float(stream.get("duration")),
        "bit_rate": _int(stream.get("bit_rate")), "field_order": stream.get("field_order"),
        "color": {"range": _tag(stream.get("color_range")), "primaries": _tag(stream.get("color_primaries")),
                  "transfer": _tag(stream.get("color_transfer")), "matrix": _tag(stream.get("color_space"))},
    }


def summarise_audio(stream: dict) -> dict:
    return {
        "index": stream.get("index"), "codec": stream.get("codec_name"), "profile": stream.get("profile"),
        "sample_rate": _int(stream.get("sample_rate")), "channels": stream.get("channels"),
        "layout": stream.get("channel_layout"), "duration_s": _float(stream.get("duration")),
        "bit_rate": _int(stream.get("bit_rate")), "language": stream.get("tags", {}).get("language"),
    }


def warnings_for(summary: dict) -> list[str]:
    out: list[str] = []
    name = summary["file"].lower()
    for v in summary["video"]:
        colour = v["color"]
        rgb = bool(v["pix_fmt"]) and ml.is_rgb(v["pix_fmt"])
        missing = [k for k in ("primaries", "transfer", "matrix", "range") if colour[k] is None]
        if missing and not rgb:
            out.append(f"colour untagged ({', '.join(missing)}): players will guess")
        if colour["range"] == "pc" and not rgb:
            out.append("full-range YUV: many players and platforms expect limited range")
        if v["width"] % 2 or v["height"] % 2:
            out.append("odd dimensions: cannot be encoded as 4:2:0")
        if v["sar"] not in (None, "1:1"):
            out.append(f"non-square pixels (SAR {v['sar']})")
        if v["rotation"]:
            out.append(f"rotation metadata {v['rotation']} degrees: some tools ignore it")
        if v["field_order"] not in (None, "progressive", "unknown"):
            out.append(f"interlaced ({v['field_order']}): deinterlace before progressive delivery")
        if v["codec"] == "h264" and v["pix_fmt"] != "yuv420p":
            out.append(f"H.264 {v['pix_fmt']} will not play in most browsers and hardware decoders")
        if v["codec"] == "hevc" and v["codec_tag"] == "hev1" and name.endswith(MP4_LIKE):
            out.append("HEVC tagged hev1: Apple players expect hvc1")
        if v.get("variable_frame_rate"):
            out.append("variable frame rate")
    if summary.get("faststart") is False and name.endswith((".mp4", ".m4v", ".m4a")):
        out.append("moov atom after media data: playback cannot start before the whole file arrives")
    if summary.get("decode_errors"):
        out.append("decode errors: the file is damaged or truncated")
    frames = summary["video"][0]["frames"] if summary["video"] else None
    decoded = summary.get("decoded_frames")
    if frames and decoded is not None and decoded != frames:
        out.append(f"container declares {frames} frames but {decoded} decode (truncation or a trimming edit list)")
    return out


def inspect(path: str | Path, ffprobe: str, *, timing: bool = False, decode: bool = False,
            loudness: bool = False, ffmpeg: str | None = None) -> dict:
    path = Path(path)
    if not path.is_file():
        raise ffutil.ToolError(f"file not found: {path}")
    info = ffutil.probe(path, ffprobe)
    fmt = info.get("format", {})
    real = [s for s in info.get("streams", []) if not s.get("disposition", {}).get("attached_pic")]
    summary = {
        "schema": "media-summary/1", "file": path.name, "size_bytes": path.stat().st_size,
        "container": fmt.get("format_name"), "duration_s": _float(fmt.get("duration")),
        "bit_rate": _int(fmt.get("bit_rate")),
        "video": [summarise_video(s) for s in real if s.get("codec_type") == "video"],
        "audio": [summarise_audio(s) for s in real if s.get("codec_type") == "audio"],
        "other_streams": [s.get("codec_type") for s in real if s.get("codec_type") not in ("video", "audio")],
    }
    if path.suffix.lower() in MP4_LIKE:
        boxes = ml.scan_boxes(path)
        summary["faststart"] = boxes["faststart"]
        summary["edit_list"] = boxes["edit_list"]
    if timing and summary["video"]:
        done = ffutil.run([ffprobe, "-v", "error", "-select_streams", str(summary["video"][0]["index"]),
                           "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(path)])
        pts = [float(x.split(",")[0]) for x in done.stdout.split() if x.split(",")[0] not in ("", "N/A")]
        summary["video"][0]["variable_frame_rate"] = ml.is_variable_rate(pts)
    if decode:
        ffmpeg = ffutil.find_tool("ffmpeg", ffmpeg)
        cmd = [ffmpeg, "-v", "error", "-nostdin", "-xerror", "-i", str(path), "-map", "0:v?", "-map", "0:a?",
               "-f", "null", "-"]
        done = ffutil.run(cmd, check=False)
        summary["decode_errors"] = done.returncode != 0 or bool(done.stderr.strip())
        if summary["video"]:
            count = ffutil.run([ffprobe, "-v", "error", "-select_streams", str(summary["video"][0]["index"]),
                                "-count_frames", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0",
                                str(path)], check=False).stdout.strip().split(",")[0]
            summary["decoded_frames"] = _int(count)
    if loudness and summary["audio"]:
        summary["loudness"] = ffutil.measure_loudness(path, ffutil.find_tool("ffmpeg", ffmpeg))
    summary["warnings"] = warnings_for(summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", help="media files")
    p.add_argument("--timing", action="store_true", help="read packet timestamps to detect variable frame rate")
    p.add_argument("--decode", action="store_true", help="decode everything to find damage and count frames")
    p.add_argument("--loudness", action="store_true", help="measure EBU R128 loudness and true peak")
    p.add_argument("--output", type=Path, help="write JSON here instead of standard output")
    p.add_argument("--ffmpeg")
    p.add_argument("--ffprobe")
    args = p.parse_args(argv)
    try:
        ffprobe = ffutil.find_tool("ffprobe", args.ffprobe)
        results = [inspect(f, ffprobe, timing=args.timing, decode=args.decode, loudness=args.loudness,
                           ffmpeg=args.ffmpeg) for f in args.files]
        text = json.dumps(results[0] if len(results) == 1 else results, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0
    except (ffutil.ToolError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
