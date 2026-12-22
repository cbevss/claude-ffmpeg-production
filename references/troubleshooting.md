# Troubleshooting

"Observed" means reproduced here with FFmpeg 9.1.

## Commands that fail

| Message | Cause | Fix |
|---|---|---|
| `width not divisible by 2 (639x359)` (observed) | odd size with yuv420p | `crop=trunc(iw/2)*2:trunc(ih/2)*2` or choose an even size |
| `moov atom not found` (observed) | recording or encode was interrupted, or the download is incomplete | re-create the file; a faststart file truncated later may open and still be short |
| `Could find no file or sequence ... index in the range 0-4` (observed) | sequence starts above 4 | `-start_number N` before `-i` |
| `Value 70.000000 for parameter 'crf' out of range [0 - 63]` (observed) | SVT-AV1 wrapper limit | use 63 or lower |
| `code 1026: YUV color family cannot have RGB matrix coefficients` (observed) | `zscale` told YUV input is RGB | add `format=gbrp` first, or set the correct input matrix |
| `Option movflags not found` (observed) | output option placed before `-i` | options apply to the next file named on the command line |
| `MB rate (489600) > level limit (245760)` (observed, warning only) | forced `-level` too low | remove `-level`; x264 chose 4.2 for 1080p60 |
| 1080p H.264 reports level 5.0 and an older device refuses it (observed) | `-preset slow` uses 5 reference frames; level 4.x allows 4 at 1080p | `-refs 4` |
| `Unrecognized option` or `No such filter` | older or smaller build | `ffmpeg -h full`, `-filters`, `-encoders`; see compatibility.md |
| `Fontconfig error: Cannot load default config file` (observed on Windows) | build has no font configuration | harmless if text rendered; pass `fontfile=` to be certain |

## Exit code 0 but wrong

| Symptom | Cause | Check | Fix |
|---|---|---|---|
| Output shorter than expected, log mentions `Could not open file` (observed) | sequence gap | `encode.py` refuses; or count frames | render the frame |
| `nb_frames` says 300, only 102 decode (observed) | truncated file | `probe.py --decode` | `-xerror`, re-transfer |
| Colours shift after upload (observed with swatches) | BT.601 conversion, untagged | `ffprobe` colour keys show `unknown` | convert and tag (SKILL.md rule 1) |
| `-color_primaries bt709` had no effect (observed) | option does not override frame properties | probe output | `setparams` |
| Colours changed when adding `-colorspace` (observed) | it converts, not labels | compare a pixel | use a bitstream filter to label |
| File is `yuvj420p` / `pc` (observed from JPEG) | full range inherited | probe | `scale=in_range=pc:out_range=tv` |
| Sound early by the length of the opening silence (observed) | stream start offset ignored by a filter chain | compare `start_time` of the streams | `aresample=async=1:first_pts=0` |
| Comb teeth on moving edges | interlaced source encoded as progressive | `field_order`, `idet` | `bwdif` before scaling |
| Transparent areas show orange or noise (observed) | alpha plane dropped | look at the first frame | premultiply onto black or overlay a background |
| AAC at 96 kHz (observed) | `loudnorm` dynamic mode output | probe sample rate | `aresample=48000` or `-ar 48000` |
| Audio four times longer than video (observed) | `-shortest` with filtered streams | stream durations | `apad=whole_dur`, `atrim` |
| Encode never finishes, no error (observed on FFmpeg 8.0.1) | audio that starts after the picture padded with `apad` in the same run as libx264 | audio `start_time` above 0; the same chain finishes with `-vn` | conform the audio in its own pass, then mux it (what `encode.py` does) |
| Second audio track missing (observed) | default stream selection | probe | `-map 0` or explicit maps |
| HEVC tagged `hev1` (observed default) | muxer default | `codec_tag_string` | `-tag:v hvc1` |
| RGB source gave `High 4:4:4 Predictive` (observed) | no pixel format set | probe | `format=yuv420p` |
| Metric scores implausibly low (observed) | timestamp mismatch | compare a file with itself | `setpts=N` on both |

## Playback complaints

- Will not start until downloaded: no faststart. `ffmpeg -i in.mp4 -c copy -movflags +faststart out.mp4`.
- Plays in VLC but not in the browser or phone: check codec, profile, pix_fmt and level with `probe.py`.
- Looks different in two players: untagged colour, or one player ignores range or rotation. Tag explicitly
  and judge in the target player.
- Audio leads or lags: check `start_time` of both streams. A source whose audio starts late must keep that
  gap; `encode.py` fills it with silence (`aresample=async=1:first_pts=0`) while conforming the audio in a
  pass of its own, and the picture pass muxes the result.
- Edit lists: MP4 uses one to hide AAC priming and the B-frame delay. YouTube's upload page asks for files
  without edit lists. Remuxing the upload example with `-c copy -use_editlist 0` (observed, 25 fps, two
  B-frames) left the picture starting at 0.080 s and the audio at 0 with 21 ms of priming, so sound runs about
  59 ms early in a player. Keep the edit list unless the receiver rejects it; if it must go, encode with
  `-bf 0` to remove the picture delay, then check sync.
