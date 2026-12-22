#!/usr/bin/env python3
"""Preset-driven delivery encoder: probes the source, plans colour, size, rate and
loudness explicitly, then runs FFmpeg into a temporary file and renames on success.

Examples:
    python encode.py --preset web-h264 --input master.mov --output web.mp4
    python encode.py --preset social-h264 --input master.mov --output v.mp4 --size 1080x1920 --fit crop
    python encode.py --preset prores-422hq --input "frames/shot_%04d.png" --input-fps 24 --output shot.mov
    python encode.py --preset web-h264 --input master.mov --output web.mp4 --loudness -16 --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ffutil  # noqa: E402
import medialib as ml  # noqa: E402

PRESET_FILE = Path(__file__).resolve().parent.parent / "templates" / "presets.json"
# Stands for the temporary audio file in a planned command; execute() puts the real path in.
PREPARED_AUDIO = "<conformed-audio.mka>"


def load_presets(path: Path = PRESET_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", help="video file or printf-style image sequence such as frames/f_%%04d.png")
    p.add_argument("--output", help="output file; its extension must match the preset's container")
    p.add_argument("--preset", help="name from the preset file (see --list-presets)")
    p.add_argument("--presets-file", type=Path, default=PRESET_FILE, help="alternative preset JSON")
    p.add_argument("--list-presets", action="store_true")
    g = p.add_argument_group("picture")
    g.add_argument("--size", help="output WIDTHxHEIGHT; default keeps the source's display size")
    g.add_argument("--fit", choices=("pad", "crop", "stretch"), default="pad")
    g.add_argument("--pad-color", default="black")
    g.add_argument("--fps", help="output frame rate, e.g. 25, 29.97 or 30000/1001")
    g.add_argument("--interp", choices=("drop", "blend", "motion"), default="drop",
                   help="frame-rate method: drop/duplicate, blend, or motion interpolation")
    g.add_argument("--assume-matrix", choices=("bt709", "smpte170m"), help="matrix of an untagged YUV source")
    g.add_argument("--deinterlace", choices=("frame", "field", "off"),
                   help="needed for interlaced sources: one frame per frame (50i to 25p), one per field "
                        "(50i to 50p), or off when the file is progressive but flagged interlaced")
    g = p.add_argument_group("time and sequences")
    g.add_argument("--start", type=float, help="start time in seconds (frame accurate when re-encoding)")
    g.add_argument("--duration", type=float, help="length in seconds")
    g.add_argument("--input-fps", help="frame rate of an image sequence (required for sequences)")
    g = p.add_argument_group("rate control")
    g.add_argument("--crf", type=float, help="override the preset's constant rate factor")
    g.add_argument("--video-bitrate", help="target bitrate such as 8M; two-pass for x264 and x265")
    g = p.add_argument_group("audio")
    g.add_argument("--audio", help="replace the source audio with this file")
    g.add_argument("--no-audio", action="store_true")
    g.add_argument("--loudness", type=float, help="integrated loudness target in LUFS (measured in two passes)")
    g.add_argument("--true-peak", type=float, default=-1.5, help="true-peak ceiling in dBTP (default -1.5)")
    g.add_argument("--lra", type=float, default=20.0, help="loudness range allowed before a static gain is refused")
    g.add_argument("--loudness-mode", choices=("linear", "dynamic"), default="linear",
                   help="linear fails when a static gain cannot reach the target; dynamic allows compression")
    g = p.add_argument_group("execution")
    g.add_argument("--overwrite", action="store_true")
    g.add_argument("--tolerate-errors", action="store_true", help="continue past decode errors (drops -xerror)")
    g.add_argument("--dry-run", action="store_true", help="probe, plan and print the commands without encoding")
    g.add_argument("--report", type=Path, help="write the plan and result as JSON")
    g.add_argument("--ffmpeg")
    g.add_argument("--ffprobe")
    return p


def check_sequence(pattern: str) -> tuple[list[int], str]:
    """Return the frame numbers, refusing gaps: FFmpeg stops at the first gap and still exits 0."""
    path = Path(pattern)
    folder = path.parent
    if not folder.is_dir():
        raise ffutil.ToolError(f"sequence folder does not exist: {folder}")
    numbers = ml.sequence_numbers(path.name, [f.name for f in folder.iterdir() if f.is_file()])
    if not numbers:
        raise ffutil.ToolError(f"no files match {pattern}")
    gaps = ml.sequence_gaps(numbers)
    if gaps:
        text = ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in gaps[:10])
        raise ffutil.ToolError(f"sequence has missing frames ({text}); render them before encoding")
    zero = [n for n in numbers if (folder / (path.name % n)).stat().st_size == 0]
    if zero:
        raise ffutil.ToolError(f"empty frame files: {zero[:10]}")
    return numbers, path.name % numbers[0]


def picture_duration(info: dict, video: dict) -> float:
    """Length of the video stream in seconds (Matroska keeps it in a tag)."""
    if video.get("duration"):
        return float(video["duration"])
    tag = video.get("tags", {}).get("DURATION")
    if tag:
        hours, minutes, seconds = tag.split(":")
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    value = info.get("format", {}).get("duration")
    if not value:
        raise ffutil.ToolError("cannot determine the picture duration; remux the source first")
    return float(value)


def plan(args: argparse.Namespace) -> dict:
    """Probe the source and return the FFmpeg argument lists plus everything assumed."""
    presets = load_presets(args.presets_file)
    if args.preset not in presets:
        raise ffutil.ToolError(f"unknown preset {args.preset!r}; choose from {', '.join(sorted(presets))}")
    preset = presets[args.preset]
    ffmpeg = ffutil.find_tool("ffmpeg", args.ffmpeg)
    ffprobe = ffutil.find_tool("ffprobe", args.ffprobe)
    notes: list[str] = []
    warnings: list[str] = []

    output = Path(args.output)
    if output.suffix.lower() != "." + preset["container"]:
        raise ffutil.ToolError(f"preset {args.preset} writes .{preset['container']} files, got {output.name}")

    input_args: list[str] = []
    if ml.is_sequence_pattern(args.input):
        if not args.input_fps:
            raise ffutil.ToolError("an image sequence has no frame rate of its own: pass --input-fps")
        numbers, first = check_sequence(args.input)
        rate = ml.parse_rate(args.input_fps)
        input_args = ["-framerate", ml.rate_text(rate), "-start_number", str(numbers[0])]
        probe_target = str(Path(args.input).parent / first)
        if first.lower().endswith(".exr"):
            raise ffutil.ToolError("EXR frames are scene or linear data; bake a display transform in the "
                                   "renderer or compositor and encode the resulting PNG or TIFF sequence")
        notes.append(f"sequence of {len(numbers)} frames starting at {numbers[0]}")
    else:
        if not Path(args.input).is_file():
            raise ffutil.ToolError(f"input not found: {args.input}")
        if Path(args.input).resolve() == output.resolve():
            raise ffutil.ToolError("output would overwrite the input")
        probe_target = args.input

    info = ffutil.probe(probe_target, ffprobe)
    video = ffutil.video_stream(info)
    if video is None:
        raise ffutil.ToolError("input has no video stream")
    sar_text = video.get("sample_aspect_ratio", "1:1").replace(":", "/")
    sar = Fraction(sar_text) if sar_text not in ("0/1", "N/A") else Fraction(1)
    shown = ml.display_size(video["width"], video["height"], sar or Fraction(1), ffutil.rotation_of(video))
    target = ml.parse_size(args.size) if args.size else None
    geo = ml.plan_geometry(shown, target, args.fit)
    if target and args.fit == "crop":
        lost = ml.lost_fraction(shown, target)
        if lost > 0.001:
            warnings.append(f"centre crop discards {lost:.0%} of the picture; check framing "
                            "(multi-aspect-ratio-production)")
    if geo.scale_w > shown[0] * 1.001:
        warnings.append(f"upscaling from {shown[0]:.0f}x{shown[1]:.0f}; no detail is added")

    # Frame rate
    filters: list[str] = []
    source_rate = None
    if "-framerate" in input_args:
        source_rate = ml.parse_rate(args.input_fps)
    elif video.get("r_frame_rate") not in (None, "0/0"):
        source_rate = ml.parse_rate(video["r_frame_rate"])
    field_order = video.get("field_order", "unknown")
    if field_order in ("tt", "bb", "tb", "bt") and args.deinterlace is None:
        raise ffutil.ToolError(f"source is flagged interlaced ({field_order}); scaling it would blend the fields. Pass "
                               "--deinterlace frame or field, or --deinterlace off if the picture is progressive")
    if args.deinterlace in ("frame", "field"):
        filters.append(f"bwdif=mode=send_{args.deinterlace}:deint=all")
        if video.get("avg_frame_rate") not in (None, "0/0"):
            # Field-coded streams can report the field rate as r_frame_rate.
            source_rate = ml.snap_rate(ml.parse_rate(video["avg_frame_rate"]))
        if args.deinterlace == "field" and source_rate is not None:
            source_rate *= 2
        notes.append(f"deinterlaced with bwdif, one frame per {args.deinterlace}")
    out_rate = ml.parse_rate(args.fps) if args.fps else None
    if out_rate is None and not filters and not input_args and source_rate is not None and video.get("avg_frame_rate") not in (None, "0/0"):
        average = ml.parse_rate(video["avg_frame_rate"])
        if abs(float(average - source_rate)) / float(source_rate) > 0.005:
            out_rate = ml.snap_rate(source_rate)
            warnings.append(f"variable frame rate source (nominal {float(source_rate):.3f}, average "
                            f"{float(average):.3f}); conforming to {ml.rate_text(out_rate)}")
    if out_rate is not None:
        if source_rate is not None and source_rate != out_rate:
            notes.append(f"frame rate {ml.rate_text(source_rate)} to {ml.rate_text(out_rate)}: "
                         f"{ml.cadence(source_rate, out_rate)}")
        text = ml.rate_text(out_rate)
        filters.append({"drop": f"fps={text}", "blend": f"framerate=fps={text}",
                        "motion": f"minterpolate=fps={text}:mi_mode=mci:mc_mode=aobmc:vsbmc=1"}[args.interp])
        if args.interp != "drop":
            warnings.append(f"{args.interp} interpolation invents picture content; inspect cuts and thin detail")
    effective_rate = out_rate or source_rate or Fraction(25)

    # Colour and resize
    src_pix = video.get("pix_fmt", "yuv420p")
    keep_alpha = "alpha_pix_fmt" in preset and ml.has_alpha(src_pix)
    out_pix = preset["alpha_pix_fmt"] if keep_alpha else preset["pix_fmt"]
    primaries_ok = "out_primaries" in ffutil.filter_help(ffmpeg, "scale")
    colour = ml.plan_colour(video, out_pix, keep_alpha=keep_alpha, assume_matrix=args.assume_matrix,
                            width=geo.scale_w, height=geo.scale_h, scale_supports_primaries=primaries_ok)
    filters += colour.filters
    notes += colour.notes
    if (geo.out_w, geo.out_h) != (geo.scale_w, geo.scale_h):
        if args.fit == "pad":
            filters.append(f"pad={geo.out_w}:{geo.out_h}:{geo.pad_x}:{geo.pad_y}:color={args.pad_color}")
        else:
            filters.append(f"crop={geo.out_w}:{geo.out_h}:{geo.crop_x}:{geo.crop_y}")
    filters.append("setsar=1")

    trim: list[str] = []
    if args.start is not None:
        trim += ["-ss", f"{args.start:g}"]
    if args.duration is not None:
        trim += ["-t", f"{args.duration:g}"]

    base = [ffmpeg, "-hide_banner", "-nostdin", "-y"]
    if not args.tolerate_errors:
        base.append("-xerror")
    inputs = [*input_args, *trim, "-i", args.input]

    # Audio
    audio_source = None
    if not args.no_audio:
        if args.audio:
            if not Path(args.audio).is_file():
                raise ffutil.ToolError(f"audio file not found: {args.audio}")
            audio_source = args.audio
        elif ffutil.audio_stream(info) is not None and not input_args:
            audio_source = args.input
    audio_args: list[str] = []
    loudness = None
    audio_filters: list[str] = []
    if audio_source:
        a_info = ffutil.audio_stream(ffutil.probe(audio_source, ffprobe))
        if a_info is None:
            raise ffutil.ToolError(f"no audio stream in {audio_source}")
        channels = int(a_info.get("channels", 2))
        limit = preset.get("max_audio_channels")
        out_channels = min(channels, limit) if limit else channels
        audio_args = [*preset["audio"], "-ac", str(out_channels)]
        if out_channels != channels:
            notes.append(f"audio downmixed from {channels} to {out_channels} channels")
        # Cut or pad the audio to the picture length explicitly: -shortest can overrun
        # by seconds when the two streams pass through separate filter chains.
        if input_args:
            length = len(numbers) / float(ml.parse_rate(args.input_fps))
        else:
            length = picture_duration(info, video)
        length -= args.start or 0.0
        if args.duration is not None:
            length = min(length, args.duration)
        if length <= 0:
            raise ffutil.ToolError("--start is beyond the end of the picture")
        # Audio that starts after the picture, or has holes, gets silence so that it stays in sync.
        audio_filters.append("aresample=async=1:first_pts=0")
        layout = {1: "mono", 2: "stereo", 6: "5.1"}.get(out_channels)
        conform = [f"aformat=channel_layouts={layout}"] if layout else []
        # The same section of the source is read for measuring and for conforming.
        a_trim = ["-t", f"{length:.6f}"]
        if audio_source == args.input and args.start is not None:
            a_trim = ["-ss", f"{args.start:g}", *a_trim]
        if args.loudness is not None:
            # Measure exactly what will be encoded: same section, same downmix.
            first = [ffmpeg, "-hide_banner", "-nostdin", "-nostats", *a_trim, "-i", audio_source,
                     "-map", "0:a:0", "-af",
                     ",".join([*conform, f"loudnorm=I={args.loudness:g}:TP={args.true_peak:g}:"
                                         f"LRA={args.lra:g}:print_format=json"]),
                     "-f", "null", "-"]
            measured = ffutil.last_json_object(ffutil.run(first).stderr)
            chosen = ml.plan_loudness(measured, args.loudness, args.true_peak, args.lra,
                                      allow_dynamic=args.loudness_mode == "dynamic")
            if chosen.mode == "fail":
                raise ffutil.ToolError(chosen.reason)
            loudness = {"measured": measured, "mode": chosen.mode, "gain_db": round(chosen.gain_db, 2),
                        "reason": chosen.reason}
            notes.append(f"loudness: {chosen.mode} ({chosen.reason})")
            if chosen.filter:
                audio_filters += [*conform, chosen.filter, "aresample=48000"]
        audio_filters += [f"apad=whole_dur={length:.6f}", f"atrim=duration={length:.6f}"]
    elif args.loudness is not None:
        warnings.append("--loudness given but there is no audio to normalise")

    # Rate control
    rc: list[str] = []
    passes = 1
    kind = preset["rate_control"]
    crf = args.crf if args.crf is not None else preset.get("crf")
    if args.video_bitrate:
        if kind == "none":
            raise ffutil.ToolError(f"{args.preset} is an intermediate codec with no bitrate control")
        rc = ["-b:v", args.video_bitrate]
        passes = 2 if kind in ("x264", "x265") else 1
    elif kind != "none":
        rc = ["-crf", f"{crf:g}"]
    gop: list[str] = []
    if "gop_seconds" in preset:
        gop = ["-g", str(ml.gop_frames(effective_rate, preset["gop_seconds"]))]
    extra: list[str] = []
    if kind == "x265":
        extra = ["-x265-params", "log-level=error"]
    if kind == "svtav1" and preset.get("svtav1_params"):
        extra = ["-svtav1-params", preset["svtav1_params"]]

    video_args = [*preset["video"], *rc, *gop, *extra]
    maps = ["-map", f"0:{video['index']}" if not input_args else "0:v:0"]
    meta = ["-map_metadata", "-1", "-map_chapters", "-1"]
    vf = ["-vf", ",".join(filters)]
    # The audio is conformed in a pass of its own and muxed from that file. Padding late audio in
    # the same run as libx264 never finishes on FFmpeg 8.0, and one stream cannot stall the other.
    audio_prep: list[str] | None = None
    if audio_source:
        audio_prep = [*base, *a_trim, "-i", audio_source, "-map", "0:a:0", "-vn", "-sn", "-dn",
                      "-map_metadata", "-1", "-map_chapters", "-1", "-af", ",".join(audio_filters),
                      "-c:a", "pcm_f32le"]
        inputs += ["-i", PREPARED_AUDIO]
    main = [*base, *inputs, *maps]
    if audio_source:
        main += ["-map", "1:a:0"]
    main += [*meta, *vf, *video_args]
    if audio_source:
        main += audio_args
    else:
        main += ["-an"]
    main += preset.get("mux", [])

    return {
        "preset": args.preset, "input": args.input, "output": str(output), "passes": passes,
        "command": main, "audio_prep": audio_prep,
        "first_pass_base": [*base, *input_args, *trim, "-i", args.input, *maps, *vf, *video_args],
        "size": f"{geo.out_w}x{geo.out_h}", "fps": ml.rate_text(effective_rate),
        "loudness": loudness, "notes": notes, "warnings": warnings,
    }


def execute(job: dict) -> None:
    output = Path(job["output"])
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(f"{output.stem}.partial{output.suffix}")
    command = list(job["command"])
    prepared = None
    try:
        with tempfile.TemporaryDirectory() as work:
            if job.get("audio_prep"):
                audio_file = str(Path(work) / "audio.mka")
                prepared = ffutil.run([*job["audio_prep"], audio_file])
                command = [audio_file if part == PREPARED_AUDIO else part for part in command]
            if job["passes"] == 2:
                log = str(Path(work) / "pass")
                ffutil.run([*job["first_pass_base"], "-pass", "1", "-passlogfile", log, "-an", "-f", "null", "-"])
                command += ["-pass", "2", "-passlogfile", log]
            ffutil.run([*command, str(partial)])
        os.replace(partial, output)
    finally:
        partial.unlink(missing_ok=True)
    if prepared and job["loudness"] and job["loudness"]["mode"] in ("linear", "dynamic"):
        applied = ffutil.last_json_object(prepared.stderr)
        job["loudness"]["applied"] = applied
        if job["loudness"]["mode"] == "linear" and applied.get("normalization_type") != "linear":
            job["warnings"].append("loudnorm reported dynamic processing although a linear gain was planned")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.list_presets:
            for name, preset in load_presets(args.presets_file).items():
                print(f"{name:14} .{preset['container']}  {preset['description']}")
            return 0
        missing = [f"--{n}" for n in ("input", "output", "preset") if not getattr(args, n)]
        if missing:
            raise ffutil.ToolError(f"missing {', '.join(missing)}")
        if Path(args.output).exists() and not args.overwrite and not args.dry_run:
            raise ffutil.ToolError(f"{args.output} exists; pass --overwrite to replace it")
        job = plan(args)
        for line in job["notes"]:
            print(f"note: {line}", file=sys.stderr)
        if args.dry_run:
            if job["passes"] == 2:
                print("# two-pass: a first analysis pass with -pass 1 -an -f null precedes this command")
            if job["audio_prep"]:
                print("# the audio is conformed first, into a temporary file that the next command reads")
                print(shlex.join([*job["audio_prep"], PREPARED_AUDIO]))
            print(shlex.join([*job["command"], job["output"]]))
        else:
            execute(job)
        for line in job["warnings"]:
            print(f"warning: {line}", file=sys.stderr)
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            public = {k: v for k, v in job.items() if k != "first_pass_base"}
            public["command"] = ["ffmpeg", *job["command"][1:], job["output"]]
            if job["audio_prep"]:
                public["audio_prep"] = ["ffmpeg", *job["audio_prep"][1:], PREPARED_AUDIO]
            args.report.write_text(json.dumps(public, indent=2) + "\n", encoding="utf-8")
        if not args.dry_run:
            print(f"wrote {job['output']} ({job['size']} at {job['fps']} fps)")
        return 0
    except (ffutil.ToolError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
