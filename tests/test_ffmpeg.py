"""End-to-end tests against a real FFmpeg. Skipped when FFmpeg or an encoder is missing."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "examples"))

FFMPEG = shutil.which(os.environ.get("FFMPEG", "ffmpeg"))
FFPROBE = shutil.which(os.environ.get("FFPROBE", "ffprobe"))


def listing(flag: str) -> str:
    if not FFMPEG:
        return ""
    return subprocess.run([FFMPEG, "-hide_banner", flag], capture_output=True, text=True).stdout


ENCODERS = listing("-encoders")
FILTERS = listing("-filters")
pytestmark = pytest.mark.skipif(
    not (FFMPEG and FFPROBE and "libx264" in ENCODERS and "prores_ks" in ENCODERS),
    reason="needs ffmpeg and ffprobe with libx264 and prores_ks")

import batch  # noqa: E402
import encode  # noqa: E402
import ffutil  # noqa: E402
import make_sources  # noqa: E402
import probe  # noqa: E402
import quality_ladder  # noqa: E402
import thumbs  # noqa: E402
import verify_output  # noqa: E402


def ff(*args):
    subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-y", *args], check=True, capture_output=True)


@pytest.fixture(scope="module")
def sources(tmp_path_factory):
    if "drawtext" not in FILTERS:
        pytest.skip("this FFmpeg has no drawtext filter")
    return make_sources.build(tmp_path_factory.mktemp("src"), 640, 360, 25, 4.0)


def run_encode(*args) -> int:
    return encode.main([*args])


def summary(path, **kw):
    return probe.inspect(path, FFPROBE, ffmpeg=FFMPEG, **kw)


def pixel(path, matrix="bt709"):
    done = subprocess.run([FFMPEG, "-v", "error", "-i", str(path), "-frames:v", "1", "-vf",
                           f"scale=in_color_matrix={matrix},format=rgb24", "-f", "rawvideo", "-"],
                          check=True, capture_output=True)
    return list(done.stdout[:3])


def test_web_encode_is_tagged_timed_and_loud_enough(sources, tmp_path):
    out = tmp_path / "web.mp4"
    assert run_encode("--preset", "web-h264", "--input", str(sources["master"]), "--output", str(out),
                      "--loudness", "-18", "--fps", "25") == 0
    s = summary(out, decode=True, loudness=True, timing=True)
    v = s["video"][0]
    assert v["color"] == {"range": "tv", "primaries": "bt709", "transfer": "bt709", "matrix": "bt709"}
    assert (v["frames"], s["decoded_frames"], s["decode_errors"], s["faststart"]) == (100, 100, False, True)
    assert v["variable_frame_rate"] is False
    assert abs(s["audio"][0]["duration_s"] - 4.0) < 0.03
    assert abs(s["loudness"]["integrated_lufs"] + 18) < 0.6
    assert s["audio"][0]["sample_rate"] == 48000
    assert not list(tmp_path.glob("*.partial*"))


def test_rgb_source_keeps_its_colour(tmp_path):
    still = tmp_path / "f_0001.png"
    ff("-f", "lavfi", "-i", "color=c=0x00FF00:s=1280x720,format=rgb24", "-frames:v", "1", str(still))
    out = tmp_path / "green.mp4"
    assert run_encode("--preset", "web-h264", "--input", str(tmp_path / "f_%04d.png"), "--input-fps", "25",
                      "--output", str(out)) == 0
    r, g, b = pixel(out, "bt709")
    assert g > 248 and r < 6 and b < 6


def test_transparency_is_flattened_to_black(tmp_path):
    ff("-f", "lavfi", "-i", "color=c=0xFF8000:s=64x64:d=0.2,format=rgba,colorchannelmixer=aa=0",
       "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", str(tmp_path / "a.mov"))
    out = tmp_path / "flat.mp4"
    assert run_encode("--preset", "web-h264", "--input", str(tmp_path / "a.mov"), "--output", str(out)) == 0
    assert max(pixel(out)) < 8


def test_pad_to_vertical_and_prores(sources, tmp_path):
    vertical = tmp_path / "v.mp4"
    assert run_encode("--preset", "social-h264", "--input", str(sources["master"]), "--output", str(vertical),
                      "--size", "360x640") == 0
    assert (summary(vertical)["video"][0]["width"], summary(vertical)["video"][0]["height"]) == (360, 640)
    mezzanine = tmp_path / "m.mov"
    assert run_encode("--preset", "prores-422hq", "--input", str(sources["master"]), "--output", str(mezzanine)) == 0
    v = summary(mezzanine)["video"][0]
    assert (v["profile"], v["codec_tag"], v["pix_fmt"]) == ("HQ", "apch", "yuv422p10le")


def test_sequence_gap_is_refused_and_nothing_is_written(sources, tmp_path, capsys):
    frames = tmp_path / "frames"
    shutil.copytree(sources["pattern"].parent, frames)
    (frames / "spot_0050.png").unlink()
    out = tmp_path / "gap.mp4"
    assert run_encode("--preset", "preview-h264", "--input", str(frames / "spot_%04d.png"), "--input-fps", "25",
                      "--output", str(out)) == 2
    assert "missing frames (50)" in capsys.readouterr().err
    assert not out.exists()


def test_existing_output_is_protected(sources, tmp_path):
    out = tmp_path / "keep.mp4"
    out.write_bytes(b"keep")
    assert run_encode("--preset", "web-h264", "--input", str(sources["master"]), "--output", str(out)) == 2
    assert out.read_bytes() == b"keep"


def test_truncated_file_is_reported(sources, tmp_path):
    full = tmp_path / "full.mp4"
    assert run_encode("--preset", "preview-h264", "--input", str(sources["master"]), "--output", str(full)) == 0
    cut = tmp_path / "cut.mp4"
    data = full.read_bytes()
    cut.write_bytes(data[: len(data) // 2])
    s = summary(cut, decode=True)
    assert s["decode_errors"] is True
    assert s["decoded_frames"] < s["video"][0]["frames"]


def test_verifier_passes_and_fails(sources, tmp_path):
    out = tmp_path / "web.mp4"
    assert run_encode("--preset", "web-h264", "--input", str(sources["master"]), "--output", str(out),
                      "--size", "640x360", "--loudness", "-16") == 0
    spec = json.loads((ROOT / "templates" / "spec-web-h264.json").read_text(encoding="utf-8"))
    spec["video"].update(width=640, height=360)
    report = verify_output.verify(out, spec, FFMPEG, FFPROBE)
    assert report["passed"], [c for c in report["checks"] if not c["ok"]]
    spec["video"]["width"] = 1280
    report = verify_output.verify(out, spec, FFMPEG, FFPROBE)
    assert [c["check"] for c in report["checks"] if not c["ok"]] == ["video.width"]


def test_batch_resumes(sources, tmp_path):
    shutil.copy(sources["master"], tmp_path / "master.mov")
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"jobs": [{"id": "one", "preset": "preview-h264", "input": "master.mov",
                                              "output": "out/one.mp4"}]}), encoding="utf-8")
    assert batch.main([str(manifest)]) == 0
    first = (tmp_path / "out" / "one.mp4").stat().st_mtime_ns
    assert batch.main([str(manifest)]) == 0
    assert (tmp_path / "out" / "one.mp4").stat().st_mtime_ns == first
    results = json.loads((tmp_path / "m.results.json").read_text(encoding="utf-8"))
    assert results["jobs"][0]["skipped"] is True


def test_thumbnail_and_sheet(sources, tmp_path):
    sheet = tmp_path / "sheet.png"
    assert thumbs.main([str(sources["master"]), "--output", str(sheet), "--sheet", "3x2", "--width", "160"]) == 0
    v = ffutil.probe(sheet, FFPROBE)["streams"][0]
    assert (v["width"], v["height"]) == (3 * 160 + 2 * 4 + 2 * 4, 2 * 90 + 4 + 2 * 4)
    still = tmp_path / "poster.jpg"
    assert thumbs.main([str(sources["master"]), "--output", str(still)]) == 0
    assert still.stat().st_size > 0


def test_matroska_reference_is_compared_frame_for_frame(tmp_path):
    """Millisecond timestamps must not shift the metric onto the wrong frame."""
    ref = tmp_path / "ref.mkv"
    ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=1", "-vf", "format=yuv420p", "-c:v", "ffv1", str(ref))
    lossless = tmp_path / "same.mp4"
    ff("-i", str(ref), "-c:v", "libx264", "-qp", "0", str(lossless))
    assert quality_ladder.measure(FFMPEG, lossless, ref, "ssim", "30", "yuv420p") > 0.9999


def test_external_audio_is_measured_over_the_used_section(sources, tmp_path):
    """A loud tail beyond the end of the picture must not change the gain."""
    long_bed = tmp_path / "long.wav"
    ff("-f", "lavfi", "-i", "aevalsrc='if(lt(t,4),0.05,0.8)*sin(2*PI*440*t)':s=48000:d=12", "-ac", "2", str(long_bed))
    out = tmp_path / "a.mp4"
    assert run_encode("--preset", "preview-h264", "--input", str(sources["master"]), "--audio", str(long_bed),
                      "--output", str(out), "--loudness", "-20") == 0
    s = summary(out, loudness=True)
    assert abs(s["loudness"]["integrated_lufs"] + 20) < 0.6
    assert abs(s["audio"][0]["duration_s"] - 4.0) < 0.03


def test_1080p_stays_within_level_4_1(tmp_path):
    """x264's slow preset alone uses 5 reference frames, which raises 1080p to level 5.0."""
    src = tmp_path / "s.mkv"
    ff("-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=25:d=0.4", "-c:v", "ffv1", str(src))
    out = tmp_path / "o.mp4"
    assert run_encode("--preset", "web-h264", "--input", str(src), "--output", str(out)) == 0
    assert summary(out)["video"][0]["level"] <= 41


def test_untagged_hd_alpha_keeps_its_colour(tmp_path):
    """Flattening must read untagged HD as BT.709, not with FFmpeg's BT.601 default."""
    src = tmp_path / "a.mov"
    ff("-f", "lavfi", "-i", "color=c=0x00FF00:s=1280x720:d=0.2,format=rgba", "-vf",
       "scale=out_color_matrix=bt709:out_range=tv,format=yuva444p10le,setparams=colorspace=unknown",
       "-c:v", "prores_ks", "-profile:v", "4444", str(src))
    out = tmp_path / "o.mp4"
    assert run_encode("--preset", "web-h264", "--input", str(src), "--output", str(out)) == 0
    r, g, b = pixel(out)
    assert g > 246 and r < 9 and b < 9


def test_greyscale_sequence_encodes(tmp_path):
    ff("-f", "lavfi", "-i", "color=c=0x808080:s=64x64,format=gray", "-frames:v", "1", str(tmp_path / "g_0001.png"))
    out = tmp_path / "g.mp4"
    assert run_encode("--preset", "web-h264", "--input", str(tmp_path / "g_%04d.png"), "--input-fps", "25",
                      "--output", str(out)) == 0
    assert all(abs(c - 128) <= 2 for c in pixel(out))


def test_late_audio_stays_in_sync(tmp_path):
    src = tmp_path / "late.mov"
    ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=4", "-itsoffset", "1", "-f", "lavfi", "-i",
       "sine=f=440:r=48000:d=2", "-c:v", "libx264", "-c:a", "pcm_s16le", str(src))
    out = tmp_path / "o.mp4"
    assert run_encode("--preset", "preview-h264", "--input", str(src), "--output", str(out)) == 0
    assert abs(summary(out)["audio"][0]["duration_s"] - 4.0) < 0.03
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(out), "-map", "0:a", "-ac", "1", "-ar", "48000",
                          "-f", "s16le", "-"], check=True, capture_output=True).stdout
    samples = memoryview(raw).cast("h")
    first = next(i for i, s in enumerate(samples) if abs(s) > 1000) / 48000
    assert abs(first - 1.0) < 0.03


def test_audio_is_conformed_in_its_own_pass(sources, tmp_path, capsys):
    """Padding late audio beside libx264 never finished on FFmpeg 8.0: the picture pass only muxes."""
    assert run_encode("--preset", "preview-h264", "--input", str(sources["master"]), "--output",
                      str(tmp_path / "o.mp4"), "--dry-run") == 0
    audio_pass, picture_pass = capsys.readouterr().out.strip().splitlines()[-2:]
    assert "apad=whole_dur" in audio_pass and "-vn" in audio_pass.split()
    assert "-af" not in picture_pass.split() and encode.PREPARED_AUDIO in picture_pass


def test_interlaced_source_needs_a_decision(tmp_path, capsys):
    src = tmp_path / "i.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=720x576:r=50:d=1", "-vf", "interlace,format=yuv420p", "-c:v", "libx264",
       "-flags", "+ildct+ilme", str(src))
    out = tmp_path / "o.mp4"
    base = ["--preset", "preview-h264", "--input", str(src), "--output", str(out), "--overwrite"]
    assert run_encode(*base) == 2
    assert "interlaced" in capsys.readouterr().err
    for mode, frames, fps in (("frame", 25, "25"), ("field", 50, "50")):
        assert run_encode(*base, "--deinterlace", mode) == 0
        v = summary(out)["video"][0]
        assert (v["average_fps"], v["field_order"]) == (fps, "progressive")
        assert abs(v["frames"] - frames) <= 1
