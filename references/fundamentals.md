# Fundamentals

## Contents

1. Containers, codecs, streams
2. Rate control and size
3. Pixel formats and dimensions
4. Colour description
5. Frame rate and time
6. Audio
7. Stream selection

## 1. Containers, codecs, streams

A container (MP4, MOV, MKV, WebM) carries streams; each stream has a codec. Changing the container is a
remux (`-c copy`, lossless, fast). Changing codec, size, rate or pixels is a transcode.

| Container | Typical content | Notes |
|---|---|---|
| MP4 | H.264, HEVC, AV1 with AAC or Opus | needs `-movflags +faststart` for progressive playback |
| MOV | ProRes with PCM | the normal mezzanine wrapper; also keeps alpha with ProRes 4444 |
| MKV | anything, including FFV1 | millisecond timestamps; safe to interrupt; not a web delivery format |
| WebM | VP9 or AV1 with Opus | VP9 is the usual route to alpha in browsers |

## 2. Rate control and size

**CRF** asks for constant quality and lets size vary. **Two-pass average bitrate** asks for a size and lets
quality vary. Use CRF unless there is a cap.

Size estimate: `bytes = (video_kbps + audio_kbps) * 1000 * seconds / 8`. For a cap:
`video_kbps = cap_MB * 8000 / seconds - audio_kbps`, then take 3 per cent off for container overhead.
Example: 30 s, 20 MB cap, 192 kbit/s audio: 8000*20/30 - 192 = 5141, so `--video-bitrate 5M`.

| Encoder | CRF range | Presets in this skill | Useful range for delivery |
|---|---|---|---|
| libx264 | 0 to 51 (8-bit); 0 is lossless | web 20, social 18, upload 16, preview 26 | 16 to 23 |
| libx265 | 0 to 51, default 28 | 22 | 20 to 26 |
| libsvtav1 (FFmpeg wrapper) | 0 to 63 | 30 | 24 to 40 |

CRF numbers are not comparable between encoders. SVT-AV1's own documentation describes a range up to 70,
but FFmpeg 9.1's wrapper rejects values above 63. The ranges in the last column are working judgement;
confirm on the actual material with `scripts/quality_ladder.py`.

x264/x265 `-preset` trades encode time for compression (`ultrafast` to `placebo`; `slow` is the usual
delivery choice). SVT-AV1 presets are numbers from 0 (slowest) to 13; 4 to 6 are a reasonable balance.

A cap on peaks in CRF mode: `-maxrate 16M -bufsize 24M` (the `social-h264` preset). `bufsize` sets the
window over which the limit is enforced; 1 to 2 times `maxrate` is usual.

YouTube's published SDR upload bitrates, for reference when a bitrate is demanded (checked 2026-12-22):

| Resolution | 24, 25, 30 fps | 48, 50, 60 fps |
|---|---|---|
| 2160p | 35 to 45 Mbit/s | 53 to 68 Mbit/s |
| 1440p | 16 | 24 |
| 1080p | 8 | 12 |
| 720p | 5 | 7.5 |

ProRes is not rate controlled by the user. Apple's target rates at 1920x1080, 29.97 fps: Proxy 45,
LT 102, 422 147, HQ 220, 4444 about 330, 4444 XQ about 500 Mbit/s. Actual rates follow picture content;
flat graphics come out far lower.

## 3. Pixel formats and dimensions

| pix_fmt | Meaning | Use |
|---|---|---|
| yuv420p | 8-bit 4:2:0 | H.264 delivery |
| yuv420p10le | 10-bit 4:2:0 | HEVC Main 10, AV1; fewer banding steps in gradients |
| yuv422p10le | 10-bit 4:2:2 | ProRes 422 |
| yuv444p10le / yuva444p10le | 10-bit 4:4:4, with alpha | ProRes 4444 (decodes back as 12-bit) |

4:2:0 needs even width and height; 4:2:2 needs even width. Coloured one-pixel text and saturated edges
soften in 4:2:0 because chroma has a quarter of the samples; make captions thicker rather than switching to
4:4:4, which most delivery players cannot decode.

**SAR, DAR.** Display width = stored width * SAR. 1440x1080 with SAR 4:3 is a 1920x1080 picture. Scale by
SAR and then `setsar=1`.

Fit mathematics, source `(sw, sh)` in square pixels, target `(tw, th)`:

- contain (pad): `k = min(tw/sw, th/sh)`
- cover (crop): `k = max(tw/sw, th/sh)`
- scaled size = `(even(sw*k), even(sh*k))`
- share lost by a centre crop = `1 - min(a, b) / max(a, b)` with `a = sw/sh`, `b = tw/th`.
  16:9 to 9:16 loses 68 per cent; 16:9 to 1:1 loses 44; 16:9 to 4:5 loses 55.

## 4. Colour description

Four independent properties, all of which should be tagged:

| Property | ffprobe key | SDR HD value | Meaning |
|---|---|---|---|
| primaries | color_primaries | bt709 | the RGB chromaticities |
| transfer | color_transfer | bt709 | code value to light |
| matrix | color_space | bt709 | RGB to Y'CbCr |
| range | color_range | tv | 8-bit luma 16 to 235 (limited) or 0 to 255 (`pc`, full) |

Other combinations: SD often uses the `smpte170m` matrix; BT.2020 wide gamut uses `bt2020` primaries with
`bt2020nc` matrix; HDR uses transfer `smpte2084` (PQ) or `arib-std-b67` (HLG).

Two operations that are easy to confuse:

- **Convert** (pixels change): `scale=in_color_matrix=...:out_color_matrix=...:in_range=...:out_range=...`,
  or `zscale` for primaries and transfer.
- **Label** (pixels unchanged): `setparams=...` in a filter chain, or the `h264_metadata` / `hevc_metadata`
  bitstream filters with `-c copy`.

Rendered stills (sRGB PNG) delivered as BT.709 video are normally converted with the BT.709 matrix and
tagged `bt709` without re-encoding the transfer curve. That is a convention, not a colourimetric identity;
if a pipeline requires an exact sRGB to BT.1886 treatment, decide it in grading.

## 5. Frame rate and time

Rates are fractions: 24000/1001, 30000/1001, 60000/1001. Frames in a cut = `seconds * rate`; a "30 second"
spot at 29.97 is 899 frames (29.996 s) or 900 (30.03 s), so ask which the spec means.

| Conversion | Nearest-frame result |
|---|---|
| 60 to 30, 50 to 25 | clean, every second frame |
| 25 or 30 to 50 or 60 | clean, each frame twice |
| 30 to 25 | one frame in six dropped |
| 24 to 30 | every fourth frame doubled |
| 24000/1001 to 24 | about one repeat every 1000 frames |

`ffprobe` reports `r_frame_rate` (nominal) and `avg_frame_rate` (frames over duration). A clear difference
means variable frame rate, common in phone and screen recordings; conform with `fps=` before editing or
delivering.

GOP length in frames = `rate * seconds`. Two seconds suits progressive download and matches Apple's HLS
advice that key frames should appear every two seconds. YouTube asks for a closed GOP of half the frame
rate with two consecutive B-frames; the `youtube-h264` preset follows that. The same page asks for MP4
without edit lists, which the preset does not follow: see "Edit lists" in troubleshooting.md for the trade.

**Interlaced video** stores two fields, taken at different moments, in each frame. ffprobe `field_order`
`tt`, `bb`, `tb` or `bt` marks it. Deinterlace before any scaling, crop or rate change: `bwdif=mode=send_frame` gives one
picture per frame (50i to 25p), `send_field` one per field (50i to 50p, keeps the motion of sport and live
material). Progressive pictures in an interlaced-flagged file (PsF) must not be deinterlaced; `idet` helps to
tell: `ffmpeg -i in.mxf -vf idet -frames:v 500 -f null -` counts progressive and interlaced frames. Telecined
film (3:2 pulldown at 29.97) needs `fieldmatch,decimate` back to 23.976, not a deinterlacer.

## 6. Audio

48 kHz throughout video work. PCM 24-bit for masters. AAC-LC for MP4 delivery: 128 to 192 kbit/s stereo is
usual; YouTube lists 384 for stereo uploads. Loudness is in LUFS, true peak in dBTP. EBU R 128 targets -23
LUFS with a -1 dBTP ceiling; R 128 s1 adds a -18 LUFS short-term maximum for adverts. Online targets such as
-14 or -16 are platform and house choices, not part of R 128: get the number from the spec
(audio-mastering owns the choice).

## 7. Stream selection

Without `-map`, FFmpeg picks one video and one audio stream per output, so a second language or a
separate music stem disappears. With `-map` only what you map is written. `-map 0` keeps everything;
`-map 0:a:0?` tolerates absence; `-map_metadata -1 -map_chapters -1` removes inherited metadata
(camera and software tags) from delivery files.
