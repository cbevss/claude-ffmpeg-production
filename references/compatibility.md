# Compatibility

Statuses: **Tested** (run here), **Documented, not tested**, **Conceptual**.

## Test environment

Windows 11; FFmpeg and ffprobe 9.1 (static build n9.1-55, 2026-12-21, with libx264, libx265, SVT-AV1 4.3.0,
prores_ks, libvmaf, zimg); Python 3.13.

| Item | Status |
|---|---|
| All six scripts, all presets, the three example tiers, previews | Tested, FFmpeg 9.1, Windows 11 |
| HDR to SDR chain, loudnorm, concat, copy trim, rotation, bitstream relabel | Tested, FFmpeg 9.1 |
| Test suite on Ubuntu 26.04 with the distribution's FFmpeg 8.0.1 (GitHub Actions) | Tested |
| Examples and previews on Linux; macOS | Documented, not tested: scripts use only the standard library and pathlib |
| FFmpeg older than 8.0 | Documented, not tested (see below) |
| Hardware encoders (NVENC, QSV, AMF, VideoToolbox) | Documented, not tested |
| Playback in browsers, phones, televisions, hosting and ad platforms | Documented, not tested |
| Apple players requiring `hvc1` | Documented, not tested (Apple HLS specification asks for `hvc1`) |

The CI workflow installs the Ubuntu distribution's FFmpeg (8.0.1 on the Ubuntu 26.04 runner) and runs the
whole test suite against it. That run found one difference from 9.1: padding audio that starts after the
picture in the same command as a libx264 encode never finished on 8.0.1, while the same audio chain alone did.
`encode.py` therefore conforms the audio in a pass of its own and muxes the result, on every version.

## Version-sensitive behaviour

| Behaviour | Note |
|---|---|
| Output `-color_*` options | Observed on 9.1: `-colorspace` and `-color_range` convert; `-color_primaries` and `-color_trc` did not apply. Older releases behave differently, which is why the scripts use `scale` plus `setparams` |
| `scale` `in_primaries` / `out_primaries` | present in 9.1; `encode.py` checks the filter help and refuses wide-gamut input without them |
| `-pass` with libx265 | worked on 9.1; on an older build check that the second pass is honoured, or use `-x265-params pass=N` |
| `loudnorm` `stats_file` | listed in 9.1; not used by the scripts |
| Native AAC encoder | 9.x defaults to a new `nmr` coder; 9.1 lists further improvements, so output differs between versions |
| `-fps_mode` | replaces the older `-vsync` |
| `-display_rotation` | used in one reference command only |

Check any build: `ffmpeg -version`, `ffmpeg -encoders`, `ffmpeg -h encoder=libx264`, `ffmpeg -h filter=scale`.

## Licensing note

FFmpeg is LGPL 2.1 or later, and becomes GPL when built with GPL parts such as libx264 and libx265. That
matters if you redistribute the binary inside a product. Codec patent licensing (AVC, HEVC) is a separate
question from software licences. See the FFmpeg legal page in `references/sources.md`.
