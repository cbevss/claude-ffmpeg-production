# Basic: one master to one verified web file

Demonstrates the minimum loop: inspect, encode with a preset, verify against a spec.

Run from the skill root:

```bash
python examples/make_sources.py
python scripts/probe.py examples/out/master.mov --loudness
python scripts/encode.py --preset web-h264 --input examples/out/master.mov --output examples/out/web.mp4 --size 1280x720 --loudness -16 --report examples/out/web.report.json
python scripts/verify_output.py examples/out/web.mp4 --spec templates/spec-web-h264.json
```

Expected result: `probe.py` reports a 1280x720, 25 fps ProRes HQ master tagged BT.709 with 24-bit PCM.
The report records the two-pass loudness decision and every filter applied. `verify_output.py` ends
with `PASSED: 25 of 25 checks passed` and exits 0.

Try breaking it: change `"width": 1280` in a copy of the spec and run again; the verifier exits 1 and
names the failing check.

Status: Tested on Windows 11 with FFmpeg 9.1 and Python 3.13.
