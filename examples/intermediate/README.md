# Intermediate: a three-file delivery from one manifest

A web file, a vertical social master and a ProRes mezzanine, each encoded from the same source and
checked against its own spec. The vertical version pads rather than crops, because a centre crop of a
16:9 frame to 9:16 throws away 68 per cent of the picture.

```bash
python examples/make_sources.py
python scripts/batch.py examples/intermediate/manifest.json --results examples/out/campaign.results.json
python scripts/batch.py examples/intermediate/manifest.json --results examples/out/campaign.results.json
```

Expected result: the first run prints `passed` for `web-720p`, `vertical` and `mezzanine`; the second
prints `skipped (unchanged)` for all three. Regenerating the sources changes their modification times,
so the next run re-encodes.

Status: Tested on Windows 11 with FFmpeg 9.1 and Python 3.13.
