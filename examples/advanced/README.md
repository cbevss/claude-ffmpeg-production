# Advanced: from a rendered image sequence to a checked delivery set

The shape of a real commercial hand-off. The source is what a renderer delivers (an RGB PNG sequence)
and a separate 24-bit audio bed. The manifest makes a ProRes mezzanine, an upload master, HEVC and AV1
versions and a two-second cutdown, converting RGB to tagged BT.709 and normalising loudness on the way.
Then the result is reviewed by eye and the CRF choice is checked with a quality ladder.

```bash
python examples/make_sources.py
python scripts/batch.py examples/advanced/manifest.json --results examples/out/spot.results.json
python scripts/thumbs.py examples/out/spot/upload.mp4 --output examples/out/spot/sheet.jpg --sheet 4x2
python scripts/quality_ladder.py --input examples/out/spot/mezzanine.mov --crf 18,23,28,33 --metric ssim --json examples/out/spot/ladder.json
```

Expected result: five jobs print `passed`; the contact sheet shows the lamp, then the name from about
1 s and the second line from 1.5 s; the ladder prints one row per CRF with bitrate and score.

What to look for:

- The sequence is checked for missing numbers before encoding. Delete one PNG and run the manifest
  again: every job stops with `sequence has missing frames`. Plain FFmpeg would have produced a short
  file and exited 0.
- Flat graphics on a gradient score high at every CRF. Metrics say little about banding, so compare the
  dark sweep by eye at the CRF you intend to ship.

Status: Tested on Windows 11 with FFmpeg 9.1 and Python 3.13. Playback on phones, televisions or a
hosting platform: not tested.
