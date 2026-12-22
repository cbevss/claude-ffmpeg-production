# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses semantic versioning.

## [1.0.0] - 2026-12-22

### Added

- Skill manual covering delivery encoding, colour conversion and tagging, frame-rate conversion, audio wiring, verification and failure modes observed on FFmpeg 9.1.
- `encode.py` with eight presets (web, upload, social, preview, HEVC, AV1, ProRes 422 HQ, ProRes 4444), colour and geometry planning, two-pass loudness, deinterlacing, image-sequence gap checks and write-then-rename output.
- `probe.py` (normalised JSON summary), `verify_output.py` (spec checks), `batch.py` (resumable manifests), `thumbs.py` (stills and contact sheets), `quality_ladder.py` (CRF against SSIM, PSNR or VMAF).
- Seven reference files, delivery templates and spec files, three example tiers with synthetic source media, preview images and tests.
