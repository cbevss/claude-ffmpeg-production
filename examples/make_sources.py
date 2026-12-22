#!/usr/bin/env python3
"""Generate the media the examples use: a fictional product spot, entirely synthetic.

Writes to the chosen folder (default: examples/out, which git ignores):
    frames/spot_0001.png ...  RGB image sequence, as a renderer would deliver it
    bed.wav                   48 kHz 24-bit synthesised music bed with a pulse
    master.mov                ProRes 422 HQ mezzanine, BT.709 tagged, with the bed

    python examples/make_sources.py
    python examples/make_sources.py --size 640x360 --seconds 2
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import ffutil  # noqa: E402
import medialib as ml  # noqa: E402

BED = ("0.20*sin(2*PI*110*t)+0.12*sin(2*PI*164.81*t)+0.08*sin(2*PI*220*t)"
       "+0.35*sin(2*PI*880*t)*exp(-24*mod(t\\,0.5))")


def scene(width: int, height: int, fps: int, seconds: float) -> str:
    """A lamp on a dark sweep: the glow drifts, the caption arrives after one second."""
    h = height
    return (
        f"gradients=s={width}x{h}:r={fps}:d={seconds}:c0=0x0B1020:c1=0x1F2A44:x0=0:y0=0:x1=0:y1={h}:speed=0.00001:seed=1[bg];"
        f"color=c=0xFFB347:s={h // 3}x{h // 6}:r={fps}:d={seconds},format=rgba,"
        f"geq=r=255:g=179:b=71:a='255*lt(hypot((X-W/2)/(W/2)\\,(Y-H)/H)\\,1)'[shade];"
        f"color=c=0xD9DEE8:s={max(2, h // 60)}x{h // 3}:r={fps}:d={seconds}[stem];"
        f"[bg][stem]overlay=x=(W-w)/2:y=H*0.36[a];"
        f"[a][shade]overlay=x='(W-w)/2+W*0.04*sin(2*PI*t/4)':y=H*0.24:shortest=1,"
        f"drawbox=x=iw*0.2:y=ih*0.69:w=iw*0.6:h=2:color=0x5A6784:t=fill,"
        f"drawtext=text='MERIDIAN':fontsize={h // 11}:fontcolor=white:x=(w-tw)/2:y=h*0.74:enable='gte(t,1)',"
        f"drawtext=text='a fictional lamp':fontsize={h // 24}:fontcolor=0xB8C0D4:x=(w-tw)/2:y=h*0.86:"
        f"enable='gte(t,1.5)',format=rgb24[out]"
    )


def build(folder: Path, width: int, height: int, fps: int = 25, seconds: float = 4.0,
          ffmpeg: str | None = None) -> dict:
    ffmpeg = ffutil.find_tool("ffmpeg", ffmpeg)
    frames = folder / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    for old in frames.glob("spot_*.png"):
        old.unlink()
    pattern = frames / "spot_%04d.png"
    count = int(round(seconds * fps))
    ffutil.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-filter_complex", scene(width, height, fps, seconds),
                "-map", "[out]", "-frames:v", str(count), str(pattern)])
    bed = folder / "bed.wav"
    ffutil.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                f"aevalsrc='{BED}|{BED}':s=48000:d={seconds}", "-c:a", "pcm_s24le", str(bed)])
    master = folder / "master.mov"
    ffutil.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-framerate", str(fps), "-i", str(pattern), "-i", str(bed),
                "-vf", "scale=out_color_matrix=bt709:out_range=tv:flags=lanczos+accurate_rnd+full_chroma_int,"
                       "format=yuv422p10le,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
                "-c:v", "prores_ks", "-profile:v", "hq", "-vendor", "apl0", "-c:a", "copy", str(master)])
    return {"frames": count, "pattern": pattern, "bed": bed, "master": master}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out")
    p.add_argument("--size", default="1280x720")
    p.add_argument("--fps", type=int, default=25)
    p.add_argument("--seconds", type=float, default=4.0)
    p.add_argument("--ffmpeg")
    args = p.parse_args(argv)
    try:
        width, height = ml.parse_size(args.size)
        made = build(args.out, width, height, args.fps, args.seconds, args.ffmpeg)
    except (ffutil.ToolError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {made['frames']} frames, {made['bed'].name} and {made['master'].name} in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
