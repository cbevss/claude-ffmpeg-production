---
name: ffmpeg-production
description: "FFmpeg and ffprobe delivery: H.264, HEVC, AV1, ProRes and social encodes, inspection, two-pass loudness, scaling, frame rate, colour tags, image sequences, thumbnails, batch and output validation. Use for washed-out or shifted colour, files that will not play, wrong size, fps or duration, truncated or out-of-sync exports. Not for mix decisions (audio-mastering), grading (cinematic-colour-grading) or reframing (multi-aspect-ratio-production)."
license: MIT
compatibility: "Guidance applies to any recent FFmpeg. Scripts need Python 3 (tested 3.13) and ffmpeg plus ffprobe on PATH (tested with FFmpeg 9.1); libx264, libx265 and libsvtav1 are needed for their presets."
metadata:
  author: cbevss
  version: "1.0.0"
  collection: cinematic-production-skills
  category: video-production
---

# FFmpeg Production

Turn masters and rendered sequences into delivery files that are correct by measurement. Core
principle: FFmpeg often exits 0 after doing the wrong thing (guessing a colour matrix, stopping at a
missing frame, ignoring an option), so state every property explicitly and verify the file that came out,
not the command that went in.

## Settle first

Inspect before asking: `python "${CLAUDE_SKILL_DIR}/scripts/probe.py" input.mov --timing --decode --loudness`.
It answers codec, size, SAR, rotation, exact frame rate, VFR, colour tags, alpha, audio layout,
loudness and damage. Then ask only what the file cannot tell you:

1. Where will each file play or be uploaded, and is there a written spec (size, fps, bitrate, size cap, loudness)?
2. If the shape changes: pad or crop? (Who decides framing?)
3. Is a mezzanine needed for further editing, and must alpha survive?
4. For an untagged source: what made it? (Determines the matrix.)

## Choose the approach

| Need | Use | Avoid |
|---|---|---|
| Website or general playback | `web-h264` (CRF 20, 8-bit 4:2:0, faststart) | 4:4:4 or 10-bit H.264 |
| Platform upload | `youtube-h264` or `social-h264` with `--size` | re-uploading an already compressed delivery copy |
| Smaller files for Apple and modern devices | `hevc` (10-bit, `hvc1`) | the default `hev1` tag |
| Smallest files, modern browsers | `av1` | AV1 as the only rendition if old hardware matters |
| Editing hand-off, archive of a finished cut | `prores-422hq` | H.264 as a mezzanine |
| Alpha for compositing | `prores-4444` | any H.264 preset (flattens to black) |
| Hard bitrate or size cap | `--video-bitrate` (two-pass for x264/x265) | guessing a CRF until it fits |
| Cut without re-encoding | `-c copy`, then verify | copy trims for anything confidential (hidden pre-roll) |
| Interlaced source (`field_order` not `progressive`) | `--deinterlace frame` (50i to 25p) or `field` (50i to 50p) | scaling before deinterlacing, which blends the fields for good |
| Change only colour tags | `-bsf:v h264_metadata` / `hevc_metadata` with `-c copy` | re-encoding to "relabel" |

## Workflow

1. **Probe** every source. Exit check: colour, fps and duration known, or the assumption written down.
2. **Write the spec** as JSON, starting from `templates/spec-web-h264.json`. Replace its size, fps, `duration_s`, loudness and
   size cap with the job's own values. Exit check: every requirement is a key.
3. **Dry run**: `encode.py ... --dry-run`. `batch.py manifest.json --dry-run` prints the same notes per job.
   Exit check: read the notes (assumed matrix, cadence, crop loss, loudness mode).
4. **Encode** (`encode.py`, or `batch.py` for more than two files). Exit check: exit code 0 and the report saved.
5. **Verify** with `verify_output.py`. Exit check: all checks pass; warnings explained.
6. **Look and listen**: contact sheet with `thumbs.py --sheet`, play one file per codec on the target device.
   Exit check: first frame, last frame, captions and audio confirmed by a person, or reported as not checked.

## Rules and reasons

1. **Convert and tag colour in the filter chain**:
   `scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709`.
   FFmpeg's RGB to YUV default is BT.601 and untagged; HD players assume BT.709, so greens and reds shift.
2. **Do not rely on output `-color_primaries` / `-color_trc`.** In 9.1 they left untagged frames untagged and
   did not override tagged ones. Output `-colorspace` and `-color_range` do act, by converting pixels.
3. **Always set `-pix_fmt` or end the chain in `format=`.** RGB input into libx264 otherwise gives 4:4:4, which most players refuse.
4. **Check image sequences for gaps first.** FFmpeg stops at the first hole, writes a short file and exits 0.
5. **Use `-xerror` for delivery encodes and decode checks.** A truncated MP4 can decode with exit 0.
6. **State the frame rate**: `-framerate` before `-i` for sequences, `fps=` filter for conversion. Keep NTSC
   rates exact (`30000/1001`, never `29.97` in arithmetic).
7. **Cut and pad audio to the picture length** (`apad=whole_dur=D,atrim=duration=D`) in an audio-only pass,
   then mux that file. `-shortest` can overrun by seconds, and padding late audio beside libx264 hung on 8.0.
8. **After `loudnorm`, resample to 48 kHz.** Its dynamic mode outputs 192 kHz.
9. **Measure loudness in one pass, apply in a second**, and refuse silent fallback to dynamic mode. Whether a
   mix should be limited is a mastering decision.
10. **`-movflags +faststart`** on every progressive MP4; otherwise the index is at the end of the file.
11. **Write to a temporary name and rename on success.** An interrupted run must not leave a plausible file.
12. **Do not force `-level`.** x264 only warns when the stream exceeds it and still writes the label.
    Limit reference frames instead: `-preset slow` uses 5, which makes 1080p level 5.0; `-refs 4` (in the
    presets) gives 4.0 at 24 to 30 fps and 4.2 at 60.
13. **Flatten alpha deliberately** (`premultiply=inplace=1` on a planar RGBA format). Dropping the plane shows
    whatever colour sat under transparent pixels.
14. **Compare quality metrics frame for frame** (`settb=1/RATE,setpts=N` on both inputs). Millisecond
    timestamps in MKV otherwise pair the wrong frames.

## Failure, cause, fix

| Failure | Cause | Fix |
|---|---|---|
| Greens darker, reds orange on upload | BT.601 conversion or untagged file read as 709 | rule 1 |
| Washed out or crushed | full/limited range mismatch (JPEG or PNG-derived `yuvj420p`) | `in_range=pc:out_range=tv` |
| Video shorter than the render | gap in the sequence | rule 4 |
| Audio runs on after the picture | `-shortest` overrun | rule 7 |
| `width not divisible by 2` | odd size with 4:2:0 | even dimensions, or `scale=trunc(iw/2)*2:trunc(ih/2)*2` |
| Squashed picture | non-square SAR ignored | scale by SAR, then `setsar=1` |
| Judder after conversion | uneven cadence (30 to 25) | original rate, or `--interp blend`/`motion` and inspect |
| Combing on movement, or a "flagged interlaced" refusal | interlaced source | `--deinterlace`; `off` only if a frame viewed at 100 per cent shows no combing |
| Sound early by a constant amount after a remux or upload | audio start offset or edit list discarded | `references/troubleshooting.md`, playback complaints |
| Joined file plays wrongly | concat demuxer with differing parameters (still exits 0) | conform parts first, then verify |
| HEVC will not play on Apple devices | `hev1` tag | `-tag:v hvc1` |
| Trimmed copy reveals extra footage | stream copy keeps pre-roll behind an edit list | re-encode the trim |

## Acceptance criteria

- `verify_output.py` exits 0 against a spec that names codec, size, pix_fmt, fps, all four colour tags,
  duration (within one frame), audio sample rate and channels, loudness (within 0.5 LU) and true-peak ceiling.
- `decode: true`: no decode errors, decoded frames equal declared frames.
- MP4 for the web: faststart true. Audio and video durations within 0.05 s.
- A person has seen the contact sheet; anything not played on a device is reported as such.

## Scripts

All take `--help`; FFmpeg comes from `--ffmpeg`, `$FFMPEG` or PATH.

| Script | Purpose | Command |
|---|---|---|
| `scripts/encode.py` | preset encoder with colour, size, rate, loudness planning | `python "${CLAUDE_SKILL_DIR}/scripts/encode.py" --preset web-h264 --input in.mov --output out.mp4 --size 1920x1080 --loudness -16 --report out.json` |
| `scripts/probe.py` | normalised JSON summary and warnings | `python "${CLAUDE_SKILL_DIR}/scripts/probe.py" out.mp4 --timing --decode --loudness` |
| `scripts/verify_output.py` | check a file against a spec; exit 0/1/2 | `python "${CLAUDE_SKILL_DIR}/scripts/verify_output.py" out.mp4 --spec spec.json` |
| `scripts/batch.py` | resumable manifest runner with verification | `python "${CLAUDE_SKILL_DIR}/scripts/batch.py" manifest.json` |
| `scripts/thumbs.py` | thumbnail, poster frame, contact sheet | `python "${CLAUDE_SKILL_DIR}/scripts/thumbs.py" out.mp4 --output sheet.jpg --sheet 4x3` |
| `scripts/quality_ladder.py` | size against SSIM/PSNR/VMAF per CRF | `python "${CLAUDE_SKILL_DIR}/scripts/quality_ladder.py" --input master.mov --crf 18,23,28` |

`scripts/medialib.py` (pure planning) and `scripts/ffutil.py` (tool calls) support them.

## Read when

| File | Open it when |
|---|---|
| `references/fundamentals.md` | choosing codec, CRF, bitrate, pixel format, colour or rate settings and needing the numbers |
| `references/workflows.md` | running a specific job by hand: trim, join, sequence, loudness, batch, thumbnails |
| `references/advanced-techniques.md` | HDR to SDR, relabelling, two-pass, metrics, interpolation, GOPs for streaming, alpha |
| `references/troubleshooting.md` | a command fails or the output looks or sounds wrong |
| `references/quality-control.md` | signing off a delivery |
| `references/compatibility.md` | using an older FFmpeg, another OS, or claiming a player supports something |
| `references/sources.md` | a claim needs checking against its source |
| `templates/presets.json` | adding or changing a preset |
| `templates/delivery-brief.md`, `templates/manifest-campaign.json`, `templates/spec-web-h264.json` | starting a delivery |
| `examples/basic/README.md`, `examples/intermediate/README.md`, `examples/advanced/README.md` | wanting a runnable end-to-end case |

## Related skills

If a neighbour is not installed, state the boundary, do the basic step here and say what was not decided.

- audio-mastering: loudness targets, limiting, EQ and balance. Here only the wiring and measurement.
- cinematic-colour-grading: looks, view transforms, LUT design. Here only conversion and tagging.
- multi-aspect-ratio-production: protected framing and reframing. Here only scale, pad and crop arithmetic.
- social-media-advertising: placement specs, safe zones, limits. Put them into a spec JSON and check it here.
- visual-quality-assurance: black, frozen, flicker, banding analysis. Here format conformity and decoding.
- render-optimisation: producing frames faster; this skill starts when they exist.
