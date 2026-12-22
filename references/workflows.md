# Workflows

Commands assume `ffmpeg` and `ffprobe` on PATH and are written for a POSIX shell. In PowerShell keep each
command on one line and quote filter strings with double quotes.

## 1. Delivery from a graded master

1. `python scripts/probe.py master.mov --timing --decode --loudness`
   Decision: any colour tag missing: find out what exported it before assuming.
2. Copy `templates/spec-web-h264.json`, set duration, size, loudness.
3. `python scripts/encode.py --preset web-h264 --input master.mov --output web.mp4 --size 1920x1080 --loudness -16 --dry-run`
   Decision: the loudness line says `fail`: the static gain would break the true-peak ceiling. Send the mix
   back, pick a lower target, or accept compression with `--loudness-mode dynamic`.
4. Run without `--dry-run`, then `python scripts/verify_output.py web.mp4 --spec spec.json`.

## 2. Rendered image sequence

1. Frames as PNG or TIFF, zero-padded, no gaps. EXR is scene or linear data: apply the view transform in
   Blender or the compositor and export display-referred frames.
2. `python scripts/encode.py --preset prores-422hq --input "frames/shot_%04d.png" --input-fps 24 --audio mix.wav --output shot.mov`
3. Make delivery files from the sequence or this mezzanine, never from another delivery copy.

By hand:

```bash
ffmpeg -xerror -framerate 24 -start_number 1001 -i frames/shot_%04d.png -vf "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709" -c:v libx264 -crf 18 -preset slow -movflags +faststart shot.mp4
```

`-framerate` goes before `-i`. If the first number is above 4, `-start_number` is required or FFmpeg reports
that no file exists. Back to stills: `ffmpeg -i shot.mov -start_number 1001 out/shot_%04d.png`.

## 3. Trimming

| Method | Command shape | Accuracy | Caveat |
|---|---|---|---|
| re-encode | `ffmpeg -ss 1.5 -i in.mp4 -t 2 -c:v libx264 ...` | frame accurate | one generation of loss |
| stream copy | `ffmpeg -ss 1.5 -i in.mp4 -t 2 -c copy out.mp4` | starts from a key frame | earlier packets stay in the file |

In a test with a 90-frame GOP, a two second copy trim held 107 video packets while 62 decoded: the pre-roll
is hidden by an edit list and `-ignore_editlist 1` reveals it. Do not send copy trims when the discarded
footage matters.

## 4. Joining

The concat demuxer (`-f concat -safe 0 -i list.txt -c copy`) needs identical codec, size, pixel format, rate
and audio layout. Joining 320x180 and 640x360 parts exited 0 and produced a file labelled 320x180. Probe
every part; if they differ, conform each with `encode.py` using the same preset, size and fps, then join.
For cuts with transitions use the `concat` or `xfade` filters and re-encode.

## 5. Two-pass loudness by hand

```bash
ffmpeg -hide_banner -i in.wav -af loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json -f null -
# copy input_i, input_tp, input_lra, input_thresh and target_offset into the second pass
ffmpeg -i in.wav -af "loudnorm=I=-16:TP=-1.5:LRA=11:measured_I=-20.1:measured_TP=-7.2:measured_LRA=5.3:measured_thresh=-30.4:offset=0.1:linear=true:print_format=json,aresample=48000" -c:a pcm_s24le out.wav
```

(The measured numbers above are placeholders for your own first-pass values.) Check that the second pass
prints `"normalization_type": "linear"`. It stays linear only if `measured_TP + (I - measured_I) <= TP`,
`measured_LRA <= LRA`, and no measurement equals the filter's "not given" value; a measured LRA of exactly
0.00, seen with steady or very short material, triggers dynamic mode. `encode.py` handles that case with an
equivalent `volume=` gain. Measure the encoded file again, because lossy coding moves peaks.

## 6. Frame-rate conversion

```bash
ffmpeg -i in.mp4 -vf fps=25 ...                          # drop or duplicate
ffmpeg -i in.mp4 -vf framerate=fps=25 ...                # blend neighbours
ffmpeg -i in.mp4 -vf "minterpolate=fps=60:mi_mode=mci:mc_mode=aobmc:vsbmc=1" ...   # motion interpolation
```

Prefer delivering at the source rate. Blending softens motion; interpolation can tear fine detail, text and
anything that crosses a cut, so inspect every cut. Film-to-PAL "speed up" (24 played as 25) changes duration
and pitch: `-vf "setpts=PTS*24/25,fps=25" -af atempo=25/24` keeps every frame and the pitch (without `fps=25` a frame is dropped).

## 7. Batch

Write a manifest (`templates/manifest-campaign.json`): defaults plus jobs, each with `id`, `input`, `output`,
`preset`, `options` (any `encode.py` flag without dashes) and `verify`. `python scripts/batch.py manifest.json
--dry-run` plans every job first and prints its notes. Paths, including `verify`, are relative to the manifest's
folder, so copy the spec files next to it and set their duration and size. Reruns skip unchanged, passed jobs; `--only id` and `--force` override.
Jobs run one at a time because the encoders already use all cores.

## 8. Thumbnails and contact sheets

```bash
python scripts/thumbs.py cut.mp4 --output poster.jpg            # representative frame from the middle 80 %
python scripts/thumbs.py cut.mp4 --output poster.png --at 12.4  # chosen frame
python scripts/thumbs.py cut.mp4 --output sheet.jpg --sheet 5x4 # time-labelled sheet
```

The `thumbnail` filter chooses a statistically typical frame, not the best one. For a campaign poster, pick
the time by eye from the sheet and use `--at`.

## 9. Ready-made one-liners

| Task | Command |
|---|---|
| Remux MKV to MP4 | `ffmpeg -i in.mkv -map 0:v:0 -map 0:a:0? -c copy -movflags +faststart out.mp4` |
| Extract audio | `ffmpeg -i in.mov -vn -c:a pcm_s24le out.wav` |
| Replace audio | `ffmpeg -i v.mp4 -i a.wav -map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -b:a 192k out.mp4` (match lengths first) |
| Set rotation without re-encoding | `ffmpeg -display_rotation 90 -i in.mp4 -c copy out.mp4` |
| Retag HEVC for Apple | `ffmpeg -i in.mp4 -c copy -tag:v hvc1 -movflags +faststart out.mp4` |
| Frame checksums for comparison | `ffmpeg -i in.mov -map 0:v -f framemd5 out.md5` |
| Progress for another program | add `-progress pipe:1 -nostats` |
