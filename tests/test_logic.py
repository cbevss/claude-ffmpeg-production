"""Known-answer tests for the planning logic. No FFmpeg needed."""
from __future__ import annotations

import json
import struct
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import batch  # noqa: E402
import encode  # noqa: E402
import medialib as ml  # noqa: E402
import quality_ladder  # noqa: E402
import thumbs  # noqa: E402
import verify_output  # noqa: E402

SCRIPTS = ["encode.py", "probe.py", "verify_output.py", "batch.py", "thumbs.py", "quality_ladder.py"]


@pytest.mark.parametrize("script", SCRIPTS)
def test_help_exits_zero(script):
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / script), "--help"], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_ntsc_decimals_become_exact_rates():
    assert ml.parse_rate("29.97") == Fraction(30000, 1001)
    assert ml.parse_rate("23.976") == Fraction(24000, 1001)
    assert ml.rate_text(ml.parse_rate("25")) == "25"
    with pytest.raises(ValueError):
        ml.parse_rate("0/0")


def test_cadence_and_gop():
    assert ml.cadence(Fraction(30), Fraction(60)).startswith("clean")
    assert ml.cadence(Fraction(50), Fraction(25)).startswith("clean")
    assert "about 5 source frames dropped per second" in ml.cadence(Fraction(30), Fraction(25))
    assert "about 6 source frames repeated per second" in ml.cadence(Fraction(24), Fraction(30))
    assert ml.gop_frames(Fraction(30000, 1001), 2.0) == 60
    assert ml.gop_frames(Fraction(25), 0.5) == 13


def test_pad_and_crop_16_9_to_9_16():
    pad = ml.plan_geometry((1920, 1080), (1080, 1920), "pad")
    assert (pad.scale_w, pad.scale_h, pad.out_w, pad.out_h) == (1080, 608, 1080, 1920)
    assert pad.pad_y % 2 == 0 and pad.pad_y == 656
    crop = ml.plan_geometry((1920, 1080), (1080, 1920), "crop")
    assert (crop.scale_w, crop.scale_h) == (3414, 1920)
    assert crop.crop_x % 2 == 0
    assert ml.lost_fraction((1920, 1080), (1080, 1920)) == pytest.approx(1 - (9 / 16) ** 2)


def test_display_size_applies_sar_and_rotation():
    assert ml.display_size(1440, 1080, Fraction(4, 3)) == (1920, 1080)
    assert ml.display_size(1920, 1080, rotation=-90) == (1080, 1920)
    with pytest.raises(ValueError):
        ml.parse_size("641x360")


def test_bit_depth_and_alpha():
    assert [ml.bit_depth(p) for p in ("yuv420p", "yuv420p10le", "yuva444p12le", "rgb24", "rgb48le")] == [8, 10, 12, 8, 16]
    assert ml.has_alpha("yuva444p10le") and ml.has_alpha("rgba") and not ml.has_alpha("yuv420p")


def test_colour_plan_untagged_hd_assumes_709_and_sd_601():
    hd = ml.plan_colour({"pix_fmt": "yuv420p", "width": 1920, "height": 1080}, "yuv420p", keep_alpha=False)
    sd = ml.plan_colour({"pix_fmt": "yuv420p", "width": 720, "height": 576}, "yuv420p", keep_alpha=False)
    assert "in_color_matrix=bt709" in hd.filters[0]
    assert "in_color_matrix=smpte170m" in sd.filters[0]
    assert hd.filters[-1] == "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"


def test_colour_plan_full_range_alpha_and_refusals():
    jpeg = ml.plan_colour({"pix_fmt": "yuvj420p", "color_space": "bt470bg"}, "yuv420p", keep_alpha=False)
    assert "in_range=pc" in jpeg.filters[0] and "out_range=tv" in jpeg.filters[0]
    alpha = ml.plan_colour({"pix_fmt": "rgba"}, "yuv420p", keep_alpha=False)
    assert alpha.filters[:2] == ["format=gbrap", "premultiply=inplace=1"]
    for bad in ({"color_transfer": "smpte2084"}, {"color_transfer": "arib-std-b67"}, {"color_transfer": "linear"}):
        with pytest.raises(ValueError):
            ml.plan_colour({"pix_fmt": "yuv420p10le", **bad}, "yuv420p", keep_alpha=False)
    with pytest.raises(ValueError):
        ml.plan_colour({"pix_fmt": "yuv420p", "color_primaries": "bt2020"}, "yuv420p", keep_alpha=False,
                       scale_supports_primaries=False)


def test_colour_plan_greyscale_and_untagged_yuva():
    grey = ml.plan_colour({"pix_fmt": "gray", "color_space": "gbr", "color_range": "pc"}, "yuv420p", keep_alpha=False)
    assert "in_range=pc" in grey.filters[0]
    yuva = ml.plan_colour({"pix_fmt": "yuva444p10le", "width": 1920, "height": 1080}, "yuv420p", keep_alpha=False)
    assert "in_color_matrix=bt709" in yuva.filters[0] and yuva.filters[1] == "format=gbrap12le"
    assert "in_color_matrix" not in yuva.filters[3]


def measured(i, tp, lra, thresh=-30.0):
    return {"input_i": str(i), "input_tp": str(tp), "input_lra": str(lra), "input_thresh": str(thresh),
            "target_offset": "0.0"}


def test_loudness_plan_modes():
    linear = ml.plan_loudness(measured(-20, -10, 4), -16, -1.5)
    assert linear.mode == "linear" and linear.gain_db == 4 and "linear=true" in linear.filter
    steady = ml.plan_loudness(measured(-20, -10, 0.0), -16, -1.5)
    assert steady.mode == "gain" and steady.filter == "volume=4.00dB"
    assert ml.plan_loudness(measured(-20, -3, 4), -14, -1.5).mode == "fail"
    assert ml.plan_loudness(measured(-20, -3, 4), -14, -1.5, allow_dynamic=True).mode == "dynamic"
    assert ml.plan_loudness(measured(-20, -10, 15), -16, -1.5, target_lra=11).mode == "fail"
    assert ml.plan_loudness(measured("-inf", "-inf", 0), -16, -1.5).mode == "skip"


def test_sequence_numbers_and_gaps():
    names = ["f_0001.png", "f_0002.png", "f_0005.png", "f_12.png", "g_0003.png", "f_10000.png"]
    numbers = ml.sequence_numbers("f_%04d.png", names)
    assert numbers == [1, 2, 5, 10000]
    assert ml.sequence_gaps(numbers[:3]) == [(3, 4)]
    assert ml.sequence_numbers("s%d.png", ["s7.png", "s8.png"]) == [7, 8]


def test_variable_rate_tolerates_millisecond_rounding():
    mkv = [0.0, 0.033, 0.067, 0.1, 0.133]
    assert ml.is_variable_rate(mkv) is False
    assert ml.is_variable_rate([0.0, 0.033, 0.1, 0.133]) is True


def box(kind: bytes, payload: bytes = b"") -> bytes:
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def test_scan_boxes(tmp_path):
    late = tmp_path / "late.mp4"
    late.write_bytes(box(b"ftyp") + box(b"mdat", b"x" * 16) + box(b"moov", box(b"trak", box(b"edts", box(b"elst")))))
    early = tmp_path / "early.mp4"
    early.write_bytes(box(b"ftyp") + box(b"moov") + box(b"mdat", b"x"))
    assert ml.scan_boxes(late)["faststart"] is False and ml.scan_boxes(late)["edit_list"] is True
    assert ml.scan_boxes(early)["faststart"] is True and ml.scan_boxes(early)["edit_list"] is False


def test_thumbnail_maths():
    assert thumbs.sheet_times(8, 4) == [1, 3, 5, 7]
    assert thumbs.timecode(63.25) == "01:03.250"
    assert thumbs.parse_grid("4x3") == (4, 3)
    with pytest.raises(ValueError):
        thumbs.parse_grid("0x3")


def test_quality_ladder_aligns_by_frame_number():
    graph = quality_ladder.metric_graph("ssim", "30000/1001", "yuv420p")
    assert graph.count("setpts=N") == 2 and "settb=1/(30000/1001)" in graph
    assert quality_ladder.parse_crfs("28,18,28") == [18, 28]


def test_presets_are_complete():
    presets = encode.load_presets()
    for name, preset in presets.items():
        assert {"description", "container", "video", "pix_fmt", "rate_control", "audio", "mux"} <= set(preset), name
        assert preset["rate_control"] == "none" or "crf" in preset, name
        if preset["container"] == "mp4":
            assert "+faststart" in preset["mux"], name


@pytest.mark.parametrize("path", sorted((ROOT / "templates").glob("spec-*.json"))
                         + sorted((ROOT / "examples" / "advanced").glob("spec-*.json")), ids=lambda p: p.name)
def test_shipped_specs_are_valid(path):
    verify_output.validate_spec(json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("path", [ROOT / "templates" / "manifest-campaign.json",
                                  ROOT / "examples" / "intermediate" / "manifest.json",
                                  ROOT / "examples" / "advanced" / "manifest.json"], ids=lambda p: p.parent.name)
def test_shipped_manifests_load(path):
    assert batch.load_manifest(path)


def test_spec_typo_is_rejected():
    with pytest.raises(ValueError, match="colour_primaries"):
        verify_output.validate_spec({"video": {"colour_primaries": "bt709"}})


def test_evaluate_reports_each_mismatch():
    summary = {"container": "mov,mp4", "duration_s": 4.2, "size_bytes": 2_000_000, "faststart": False, "audio": [],
               "video": [{"width": 1280, "average_fps": "30000/1001", "color": {"primaries": None}}]}
    spec = {"container": "mp4", "duration_s": 4.0, "max_size_mb": 1, "faststart": True, "audio": {},
            "video": {"width": 1280, "fps": "29.97", "color_primaries": "bt709"}}
    result = {c["check"]: c["ok"] for c in verify_output.evaluate(summary, spec)}
    assert result["container"] and result["video.width"] and result["video.fps"]
    assert not any(result[k] for k in ("duration_s", "max_size_mb", "faststart", "video.color_primaries",
                                       "audio stream"))


@pytest.mark.parametrize("jobs, message", [
    ([], "non-empty"),
    ([{"id": "a", "input": "x", "output": "o.mp4", "preset": "p", "colour": 1}], "unknown key"),
    ([{"id": "a", "input": "x", "output": "o.mp4", "preset": "p"},
      {"id": "b", "input": "x", "output": "O.mp4", "preset": "p"}], "two jobs write"),
    ([{"id": "a", "input": "x", "output": "o.mp4", "preset": "p", "options": {"overwrite": True}}], "unsupported"),
])
def test_manifest_rejections(tmp_path, jobs, message):
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        batch.load_manifest(path)


def test_manifest_options_become_arguments(tmp_path):
    job = {"preset": "web-h264", "input": "a.mov", "output": "b.mp4",
           "options": {"pad-color": "black", "loudness": -16, "no_audio": False, "overwrite_x": None}}
    argv = batch.option_argv(job, tmp_path)
    assert "--loudness=-16" in argv and "--pad-color=black" in argv and "--no-audio" not in argv
