"""Pure planning logic for the FFmpeg tools: no subprocesses, importable anywhere.

Everything here is deterministic and unit-tested: rate parsing, picture geometry,
colour handling, loudness planning, image-sequence checks and MP4 box scanning.
"""
from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

# ---------------------------------------------------------------- rates and time

NAMED_RATES = {
    "23.976": Fraction(24000, 1001), "23.98": Fraction(24000, 1001),
    "29.97": Fraction(30000, 1001), "47.952": Fraction(48000, 1001),
    "59.94": Fraction(60000, 1001), "119.88": Fraction(120000, 1001),
}
STANDARD_RATES = tuple(sorted(set(NAMED_RATES.values()) | {Fraction(n) for n in (24, 25, 30, 48, 50, 60, 120)}))


def parse_rate(value) -> Fraction:
    """'30000/1001', '29.97', 25 or '25' to an exact Fraction. NTSC decimals map to /1001 rates."""
    if isinstance(value, Fraction):
        rate = value
    else:
        text = str(value).strip()
        if text in NAMED_RATES:
            return NAMED_RATES[text]
        try:
            rate = Fraction(text)
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError(f"not a frame rate: {value!r}") from exc
    if rate <= 0:
        raise ValueError(f"frame rate must be positive: {value!r}")
    return rate


def rate_text(rate: Fraction) -> str:
    return str(rate.numerator) if rate.denominator == 1 else f"{rate.numerator}/{rate.denominator}"


def snap_rate(rate: Fraction, tolerance: float = 0.01) -> Fraction:
    """The standard rate within `tolerance` (relative) of `rate`, else `rate` itself."""
    best = min(STANDARD_RATES, key=lambda s: abs(s - rate))
    return best if abs(float(best - rate)) / float(best) <= tolerance else rate


def cadence(source: Fraction, target: Fraction) -> str:
    """Describe what nearest-frame conversion does between two rates."""
    if source == target:
        return "unchanged"
    ratio = target / source
    if ratio.denominator == 1:
        return f"clean: every source frame shown {ratio.numerator} times"
    if ratio.numerator == 1:
        return f"clean: one source frame in {ratio.denominator} kept"
    change = float(target - source)
    verb = "repeated" if change > 0 else "dropped"
    every = float(source) / abs(change)
    return (f"uneven: about {abs(change):.3g} source frames {verb} per second "
            f"(one every {every:.3g} source frames), visible as judder on steady motion")


def gop_frames(rate: Fraction, seconds: float) -> int:
    """Keyframe interval in frames, never below 1."""
    return max(1, int(float(rate) * seconds + 0.5))


# ---------------------------------------------------------------- geometry


def even(value: float) -> int:
    """Nearest even integer, at least 2 (4:2:0 and 4:2:2 need even dimensions)."""
    return max(2, int(math.floor(value / 2 + 0.5)) * 2)


def parse_size(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d+)\s*[xX:]\s*(\d+)\s*", str(text))
    if not match:
        raise ValueError(f"size must look like 1920x1080, got {text!r}")
    w, h = int(match.group(1)), int(match.group(2))
    if w < 2 or h < 2 or w % 2 or h % 2:
        raise ValueError(f"size must be even and at least 2x2 for chroma-subsampled video, got {w}x{h}")
    return w, h


def display_size(width: int, height: int, sar: Fraction = Fraction(1), rotation: int = 0) -> tuple[float, float]:
    """Picture size in square pixels as a viewer sees it (FFmpeg auto-rotates on decode)."""
    w, h = width * float(sar), float(height)
    if rotation % 180 == 90:
        w, h = h, w
    return w, h


@dataclass(frozen=True)
class Geometry:
    scale_w: int
    scale_h: int
    out_w: int
    out_h: int
    pad_x: int = 0
    pad_y: int = 0
    crop_x: int = 0
    crop_y: int = 0


def plan_geometry(src: tuple[float, float], target: tuple[int, int] | None, fit: str = "pad") -> Geometry:
    """Scale/pad/crop numbers for a square-pixel source of size `src`.

    pad: whole picture visible, bars added. crop: frame filled, edges lost.
    stretch: distorted to the target. With no target the source size is kept (made even).
    """
    sw, sh = src
    if target is None:
        w, h = even(sw), even(sh)
        return Geometry(w, h, w, h)
    tw, th = target
    if fit == "stretch":
        return Geometry(tw, th, tw, th)
    if fit not in ("pad", "crop"):
        raise ValueError(f"fit must be pad, crop or stretch, got {fit!r}")
    factor = min(tw / sw, th / sh) if fit == "pad" else max(tw / sw, th / sh)
    w, h = even(sw * factor), even(sh * factor)
    if fit == "pad":
        w, h = min(w, tw), min(h, th)
        # Even offsets keep chroma aligned.
        return Geometry(w, h, tw, th, pad_x=(tw - w) // 4 * 2, pad_y=(th - h) // 4 * 2)
    w, h = max(w, tw), max(h, th)
    return Geometry(w, h, tw, th, crop_x=(w - tw) // 4 * 2, crop_y=(h - th) // 4 * 2)


def lost_fraction(src: tuple[float, float], target: tuple[int, int]) -> float:
    """Share of the source picture discarded by a centre crop to the target shape."""
    a, b = src[0] / src[1], target[0] / target[1]
    return 1 - min(a, b) / max(a, b)


# ---------------------------------------------------------------- colour

HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}
MATRIX_NAMES = {"bt709": "bt709", "smpte170m": "smpte170m", "bt470bg": "smpte170m",
                "bt2020nc": "bt2020", "bt2020c": "bt2020", "smpte240m": "smpte240m", "fcc": "fcc"}
RGB_PREFIXES = ("rgb", "bgr", "gbr", "argb", "abgr", "rgba", "bgra", "pal8", "x2rgb", "x2bgr", "0rgb", "0bgr")
UNTAGGED = (None, "", "unknown", "unspecified")


def is_rgb(pix_fmt: str) -> bool:
    return pix_fmt.startswith(RGB_PREFIXES)


def has_alpha(pix_fmt: str) -> bool:
    return pix_fmt.startswith(("yuva", "rgba", "bgra", "argb", "abgr", "gbrap", "ya")) or pix_fmt == "pal8"


def bit_depth(pix_fmt: str) -> int:
    match = re.search(r"(?:p|gray|ya)(\d{1,2})(?:le|be)$", pix_fmt)
    if match:
        return int(match.group(1))
    if re.match(r"(rgb|bgr)a?(48|64)", pix_fmt):
        return 16
    if pix_fmt.startswith("x2"):
        return 10
    return 8


@dataclass
class ColourPlan:
    filters: list[str]
    notes: list[str]


def plan_colour(video: dict, out_pix_fmt: str, *, keep_alpha: bool, assume_matrix: str | None = None,
                width: int | None = None, height: int | None = None, scale_supports_primaries: bool = True) -> ColourPlan:
    """Filters that turn a probed SDR video stream into tagged BT.709 limited range.

    `video` uses ffprobe's keys (pix_fmt, color_space, color_transfer,
    color_primaries, color_range). The returned filters include the resize when
    `width` and `height` are given, so the picture is resampled only once.
    """
    pix = video.get("pix_fmt") or "yuv420p"
    transfer = video.get("color_transfer")
    primaries = video.get("color_primaries")
    matrix = video.get("color_space")
    rng = video.get("color_range")
    notes: list[str] = []
    filters: list[str] = []
    if transfer in HDR_TRANSFERS:
        raise ValueError(f"source is HDR ({transfer}); tone-map it first (references/advanced-techniques.md)")
    if transfer == "linear":
        raise ValueError("source is linear light; apply a display transform before delivery encoding")

    flags = "flags=lanczos+accurate_rnd+full_chroma_int"
    rgb = is_rgb(pix)
    source_args: list[str] = []
    if rgb:
        notes.append("RGB source converted with the BT.709 matrix to limited range")
    else:
        if pix.startswith(("gray", "ya")):
            # Greyscale has no chroma to convert; PNG decoders label it "gbr".
            in_matrix = "bt709"
        elif assume_matrix:
            in_matrix = assume_matrix
            notes.append(f"input matrix forced to {assume_matrix}")
        elif matrix not in UNTAGGED:
            if matrix not in MATRIX_NAMES:
                raise ValueError(f"unsupported source matrix {matrix!r}")
            in_matrix = MATRIX_NAMES[matrix]
        else:
            # Players commonly treat untagged HD as BT.709 and untagged SD as BT.601.
            hd = (video.get("width") or 0) >= 1280 or (video.get("height") or 0) > 576
            in_matrix = "bt709" if hd else "smpte170m"
            notes.append(f"source matrix untagged: assumed {in_matrix} from its size; override with --assume-matrix")
        full = rng == "pc" or pix.startswith("yuvj")
        source_args = [f"in_color_matrix={in_matrix}", f"in_range={'pc' if full else 'tv'}"]
        if full:
            notes.append("full-range source scaled to limited range")

    if has_alpha(pix) and not keep_alpha:
        planar = "gbrap" if bit_depth(pix) <= 8 else "gbrap12le"
        if source_args:
            # State the matrix here: an automatic conversion to RGB would use BT.601 for untagged video.
            filters.append("scale=" + ":".join([*source_args, flags]))
            source_args = []
        filters += [f"format={planar}", "premultiply=inplace=1"]
        notes.append("alpha flattened onto black (transparent pixels would otherwise show their hidden colour)")

    args = [f"w={width}", f"h={height}"] if width and height else []
    args += [*source_args, "out_color_matrix=bt709", "out_range=tv"]
    if primaries not in UNTAGGED and primaries != "bt709":
        if not scale_supports_primaries:
            raise ValueError(f"source primaries are {primaries}; this FFmpeg's scale filter cannot convert them")
        args += [f"in_primaries={primaries}", "out_primaries=bt709"]
        notes.append(f"primaries converted from {primaries} to bt709")
    args.append(flags)
    filters.append("scale=" + ":".join(args))
    filters.append(f"format={out_pix_fmt}")
    filters.append("setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709")
    return ColourPlan(filters, notes)


# ---------------------------------------------------------------- loudness


@dataclass(frozen=True)
class LoudnessPlan:
    mode: str  # "skip", "gain", "linear", "dynamic" or "fail"
    filter: str
    gain_db: float
    reason: str


def plan_loudness(measured: dict, target_i: float, target_tp: float, target_lra: float = 11.0,
                  allow_dynamic: bool = False) -> LoudnessPlan:
    """Choose the second pass from loudnorm's first-pass JSON.

    Mirrors the conditions in af_loudnorm.c: linear normalisation needs
    measured_TP + gain <= TP, measured_LRA <= LRA and non-sentinel measurements.
    A measured LRA of exactly 0 (steady or very short material) makes the filter
    fall back to dynamic mode, so a plain gain is used instead.
    """
    i = float(measured["input_i"])
    tp = float(measured["input_tp"])
    lra = float(measured["input_lra"])
    thresh = float(measured["input_thresh"])
    if not math.isfinite(i) or i <= -70:
        return LoudnessPlan("skip", "", 0.0, "audio is silent or too short to measure; left unchanged")
    gain = target_i - i
    peak_after = tp + gain
    linear_ok = peak_after <= target_tp and lra <= target_lra
    base = f"loudnorm=I={target_i:g}:TP={target_tp:g}:LRA={target_lra:g}"
    meas = (f":measured_I={i:g}:measured_TP={tp:g}:measured_LRA={lra:g}:measured_thresh={thresh:g}"
            f":offset={float(measured.get('target_offset', 0)):g}:print_format=json")
    if linear_ok:
        if lra == 0 or thresh <= -70:
            return LoudnessPlan("gain", f"volume={gain:.2f}dB", gain,
                                "measured LRA is 0, which loudnorm treats as missing; applied the same linear gain")
        return LoudnessPlan("linear", base + meas + ":linear=true", gain, "one static gain reaches the target")
    why = (f"true peak would reach {peak_after:.1f} dBTP (ceiling {target_tp:g})" if peak_after > target_tp
           else f"measured LRA {lra:g} LU exceeds the target LRA {target_lra:g}")
    if allow_dynamic:
        return LoudnessPlan("dynamic", base + meas, gain, f"{why}; loudnorm will change the dynamics")
    return LoudnessPlan("fail", "", gain, f"{why}; a static gain cannot reach {target_i:g} LUFS. Fix the mix "
                        "(audio-mastering), choose a lower target, or pass --loudness-mode dynamic")


# ---------------------------------------------------------------- image sequences

SEQUENCE_RE = re.compile(r"%0?(\d*)d")


def is_sequence_pattern(path: str) -> bool:
    return bool(SEQUENCE_RE.search(Path(path).name))


def sequence_numbers(pattern_name: str, names: list[str]) -> list[int]:
    """Frame numbers among `names` that match a printf-style file name such as f_%04d.png."""
    match = SEQUENCE_RE.search(pattern_name)
    if not match:
        raise ValueError(f"no %d field in {pattern_name!r}")
    width = int(match.group(1) or 0)
    digits = rf"(\d{{{width},}})" if width else r"(\d+)"
    regex = re.compile(re.escape(pattern_name[:match.start()]) + digits + re.escape(pattern_name[match.end():]))
    found = []
    for name in names:
        hit = regex.fullmatch(name)
        if hit and (not width or len(hit.group(1)) == width or not hit.group(1).startswith("0")):
            found.append(int(hit.group(1)))
    return sorted(found)


def sequence_gaps(numbers: list[int]) -> list[tuple[int, int]]:
    """Inclusive ranges of missing frame numbers."""
    return [(a + 1, b - 1) for a, b in zip(numbers, numbers[1:]) if b - a > 1]


# ---------------------------------------------------------------- MP4/MOV boxes

CONTAINER_BOXES = {b"moov", b"trak", b"edts", b"mdia", b"minf", b"stbl"}


def scan_boxes(path: Path) -> dict:
    """Top-level box order plus whether any track has an edit list. Reads headers only."""
    order: list[str] = []
    edit_list = False
    size_total = path.stat().st_size

    def walk(handle, start: int, end: int, depth: int) -> None:
        nonlocal edit_list
        pos = start
        while pos + 8 <= end:
            handle.seek(pos)
            size, kind = struct.unpack(">I4s", handle.read(8))
            header = 8
            if size == 1:
                size = struct.unpack(">Q", handle.read(8))[0]
                header = 16
            elif size == 0:
                size = end - pos
            if size < header:
                break
            if depth == 0:
                order.append(kind.decode("latin-1"))
            if kind == b"elst":
                edit_list = True
            if kind in CONTAINER_BOXES:
                walk(handle, pos + header, min(pos + size, end), depth + 1)
            pos += size

    with path.open("rb") as handle:
        walk(handle, 0, size_total, 0)
    faststart = None
    if "moov" in order and "mdat" in order:
        faststart = order.index("moov") < order.index("mdat")
    return {"boxes": order, "faststart": faststart, "edit_list": edit_list}


# ---------------------------------------------------------------- timestamps


def is_variable_rate(pts: list[float], tolerance: float = 0.002) -> bool | None:
    """True when frame intervals differ by more than `tolerance` seconds.

    The tolerance absorbs the millisecond rounding of Matroska and WebM.
    """
    if len(pts) < 3:
        return None
    ordered = sorted(pts)
    deltas = [b - a for a, b in zip(ordered, ordered[1:])]
    return max(deltas) - min(deltas) > tolerance
