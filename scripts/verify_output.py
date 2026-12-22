#!/usr/bin/env python3
"""Check an encoded file against a delivery spec (JSON) and exit non-zero on failure.

    python verify_output.py web.mp4 --spec templates/spec-web-h264.json
    python verify_output.py web.mp4 --spec spec.json --json report.json

Exit codes: 0 all checks pass, 1 at least one check fails, 2 the check could not run.
Unknown spec keys are an error, so a typing mistake cannot silently disable a check.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ffutil  # noqa: E402
import medialib as ml  # noqa: E402
import probe  # noqa: E402

SPEC_KEYS = {
    "": {"name", "notes", "container", "video", "audio", "duration_s", "duration_tolerance_s",
         "max_size_mb", "faststart", "decode", "av_duration_tolerance_s"},
    "video": {"codec", "profile", "codec_tag", "width", "height", "sar", "pix_fmt", "fps", "constant_frame_rate",
              "field_order", "color_range", "color_primaries", "color_transfer", "color_matrix",
              "max_bit_rate", "min_bit_rate", "max_level"},
    "audio": {"required", "codec", "sample_rate", "channels", "loudness_lufs", "loudness_tolerance_lu",
              "max_true_peak_dbtp", "max_short_term_lufs", "forbidden"},
}


def validate_spec(spec: dict) -> None:
    for section, allowed in SPEC_KEYS.items():
        data = spec if not section else spec.get(section, {})
        if not isinstance(data, dict):
            raise ValueError(f"spec section {section!r} must be an object")
        unknown = sorted(set(data) - allowed)
        if unknown:
            raise ValueError(f"unknown spec key(s) in {section or 'the top level'}: {', '.join(unknown)}")


def evaluate(summary: dict, spec: dict) -> list[dict]:
    """Pure comparison of a probe summary with a spec. Returns one record per check."""
    checks: list[dict] = []

    def add(name, ok, expected, actual):
        checks.append({"check": name, "ok": bool(ok), "expected": expected, "actual": actual})

    def equal(name, expected, actual):
        allowed = expected if isinstance(expected, list) else [expected]
        add(name, actual in allowed, expected, actual)

    if "container" in spec:
        names = (summary.get("container") or "").split(",")
        add("container", spec["container"] in names, spec["container"], summary.get("container"))
    if "duration_s" in spec:
        tolerance = spec.get("duration_tolerance_s", 0.05)
        actual = summary.get("duration_s")
        add("duration_s", actual is not None and abs(actual - spec["duration_s"]) <= tolerance + 1e-9,
            f"{spec['duration_s']} +/- {tolerance}", actual)
    if "max_size_mb" in spec:
        size = summary["size_bytes"] / 1_000_000
        add("max_size_mb", size <= spec["max_size_mb"], spec["max_size_mb"], round(size, 3))
    if "faststart" in spec:
        equal("faststart", spec["faststart"], summary.get("faststart"))
    if spec.get("decode"):
        add("decodes cleanly", summary.get("decode_errors") is False, "no errors",
            "errors" if summary.get("decode_errors") else "no errors")
        v0 = summary["video"][0] if summary["video"] else None
        if v0 and v0.get("frames"):
            add("all frames decode", summary.get("decoded_frames") == v0["frames"], v0["frames"],
                summary.get("decoded_frames"))

    want = spec.get("video")
    if want is not None:
        if not summary["video"]:
            add("video stream", False, "present", "missing")
        else:
            v = summary["video"][0]
            for key in ("codec", "profile", "codec_tag", "width", "height", "pix_fmt", "field_order"):
                if key in want:
                    equal(f"video.{key}", want[key], v.get(key))
            if "sar" in want:
                equal("video.sar", want["sar"], v.get("sar") or "1:1")
            if "max_level" in want:
                add("video.max_level", v.get("level") is not None and v["level"] <= want["max_level"],
                    want["max_level"], v.get("level"))
            if "fps" in want:
                expected = ml.parse_rate(want["fps"])
                actual = v.get("average_fps")
                ok = actual is not None and abs(float(ml.parse_rate(actual) - expected)) < 0.001
                add("video.fps", ok, ml.rate_text(expected), actual)
            if want.get("constant_frame_rate"):
                add("video.constant_frame_rate", v.get("variable_frame_rate") is False, True,
                    None if v.get("variable_frame_rate") is None else not v["variable_frame_rate"])
            for key, tag in (("color_range", "range"), ("color_primaries", "primaries"),
                             ("color_transfer", "transfer"), ("color_matrix", "matrix")):
                if key in want:
                    equal(f"video.{key}", want[key], v["color"][tag])
            rate = v.get("bit_rate") or summary.get("bit_rate")
            if "max_bit_rate" in want:
                add("video.max_bit_rate", rate is not None and rate <= want["max_bit_rate"], want["max_bit_rate"], rate)
            if "min_bit_rate" in want:
                add("video.min_bit_rate", rate is not None and rate >= want["min_bit_rate"], want["min_bit_rate"], rate)

    want = spec.get("audio")
    if want is not None:
        present = bool(summary["audio"])
        if want.get("forbidden"):
            add("audio absent", not present, "no audio", "audio present" if present else "no audio")
        elif not present:
            add("audio stream", want.get("required", True) is False, "present", "missing")
        else:
            a = summary["audio"][0]
            for key in ("codec", "sample_rate", "channels"):
                if key in want:
                    equal(f"audio.{key}", want[key], a.get(key))
            loud = summary.get("loudness") or {}
            if "loudness_lufs" in want:
                tolerance = want.get("loudness_tolerance_lu", 0.5)
                actual = loud.get("integrated_lufs")
                add("audio.loudness_lufs", actual is not None and abs(actual - want["loudness_lufs"]) <= tolerance + 1e-9,
                    f"{want['loudness_lufs']} +/- {tolerance}", actual)
            for key, field in (("max_true_peak_dbtp", "true_peak_dbtp"), ("max_short_term_lufs", "max_short_term_lufs")):
                if key in want:
                    actual = loud.get(field)
                    add(f"audio.{key}", actual is not None and actual <= want[key] + 1e-9, want[key], actual)
            tolerance = spec.get("av_duration_tolerance_s")
            if tolerance is not None and summary["video"]:
                vd, ad = summary["video"][0].get("duration_s"), a.get("duration_s")
                difference = None if vd is None or ad is None else round(abs(vd - ad), 4)
                add("audio/video duration difference", difference is not None and difference <= tolerance,
                    f"<= {tolerance}", difference)
    return checks


def verify(path: Path, spec: dict, ffmpeg: str | None = None, ffprobe: str | None = None) -> dict:
    validate_spec(spec)
    audio = spec.get("audio") or {}
    loudness = any(k in audio for k in ("loudness_lufs", "max_true_peak_dbtp", "max_short_term_lufs"))
    timing = bool((spec.get("video") or {}).get("constant_frame_rate"))
    summary = probe.inspect(path, ffutil.find_tool("ffprobe", ffprobe), timing=timing,
                            decode=bool(spec.get("decode")), loudness=loudness, ffmpeg=ffmpeg)
    checks = evaluate(summary, spec)
    return {"file": str(path), "spec": spec.get("name"), "passed": all(c["ok"] for c in checks) and bool(checks),
            "checks": checks, "warnings": summary["warnings"]}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("--json", type=Path, help="write the report as JSON")
    p.add_argument("--quiet", action="store_true", help="print only failures and the verdict")
    p.add_argument("--ffmpeg")
    p.add_argument("--ffprobe")
    args = p.parse_args(argv)
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        report = verify(args.file, spec, args.ffmpeg, args.ffprobe)
    except (ffutil.ToolError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for check in report["checks"]:
        if not args.quiet or not check["ok"]:
            state = "PASS" if check["ok"] else "FAIL"
            print(f"{state}  {check['check']:34} expected {check['expected']}  got {check['actual']}")
    for line in report["warnings"]:
        print(f"warn  {line}")
    failed = sum(not c["ok"] for c in report["checks"])
    print(f"{'PASSED' if report['passed'] else 'FAILED'}: {len(report['checks']) - failed} of "
          f"{len(report['checks'])} checks passed")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
