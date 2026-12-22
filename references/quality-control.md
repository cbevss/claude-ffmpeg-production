# Quality control

## Before encoding

- [ ] Source probed with `--decode`: no errors, frame count as expected.
- [ ] Colour tags known, or the assumption recorded in the report.
- [ ] Frame rate constant, or a conform rate chosen.
- [ ] Interlaced sources identified and the deinterlace choice recorded.
- [ ] Sequence has no gaps or zero-byte frames.
- [ ] Spec JSON written from the delivery brief.

## Automated, per file (`verify_output.py`)

| Check | Threshold |
|---|---|
| Duration | spec value within 1 frame (0.04 s at 25 fps) |
| Decode | `-xerror` clean; decoded frames equal declared frames |
| Size in pixels, SAR | exact; SAR 1:1 |
| Codec, profile, pix_fmt, codec tag | exact |
| Frame rate | average within 0.001 fps of target, constant |
| Colour | all four tags equal to spec |
| Faststart (MP4) | true |
| File size or bitrate | under the cap with at least 3 per cent margin |
| Audio | 48 kHz, channel count as specified |
| Loudness | target within 0.5 LU (R 128 workflows allow 0.2 LU) |
| True peak | at or below the ceiling (-1 dBTP for R 128; allow headroom before lossy coding) |
| Short adverts for broadcast | maximum short-term loudness at or below -18 LUFS (R 128 s1) |
| Audio against video duration | within 0.05 s |

## By eye and ear

- [ ] Contact sheet: framing, captions complete, nothing cut by crop, no unexpected black.
- [ ] First and last frame are the intended ones (`thumbs.py --at 0`, and at duration minus one frame).
- [ ] Gradients and dark areas at 100 per cent: banding or blocking acceptable.
- [ ] Saturated red and green match the master in the target player.
- [ ] Audio played start to end: no click at either end, in sync at a visible hit.
- [ ] One file per codec played on a real target device. If not done, say so.

## Sign-off record

Keep with the files: the manifest, `*.results.json`, encode reports, the FFmpeg version
(`ffmpeg -version`, first line), and who checked playback.

Frame-level analysis (black, freeze, flicker, safe areas) belongs to visual-quality-assurance; for a quick
look `-vf blackdetect=d=0.5,freezedetect=n=-60dB:d=0.5 -f null -` lists black and frozen runs.
