<p align="center">
  <img src="assets/banner.svg" alt="FFmpeg Production: Production FFmpeg: encode, convert, inspect and verify" width="100%">
</p>

# FFmpeg Production

> Claude can turn masters and rendered sequences into delivery files with FFmpeg and prove that each file matches its specification.

[![Validate](https://github.com/cbevss/claude-ffmpeg-production/actions/workflows/validate.yml/badge.svg)](https://github.com/cbevss/claude-ffmpeg-production/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/cbevss/claude-ffmpeg-production?sort=semver)](https://github.com/cbevss/claude-ffmpeg-production/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-compatible-informational)](https://agentskills.io)
[![Claude Code](https://img.shields.io/badge/Claude%20Code-skill-8A63D2)](https://code.claude.com/docs/en/skills)

Much FFmpeg trouble does not announce itself. A sequence with a missing frame produces a short film and exit
code 0. An RGB render converted with default settings is stored with the BT.601 matrix and no tag, so HD
players show different greens and reds. This skill teaches Claude to state each property, and to check the
file that came out.

![An untagged file decoded with its own matrix and read as BT.709](assets/previews/matrix-mismatch.png)

The same untagged file, decoded with the matrix it was written with (top) and as BT.709 (bottom). Produced by
`examples/make_previews.py` with FFmpeg 9.1.

## What it does

- Encodes from presets: H.264 (web, upload, social, preview), HEVC `hvc1`, AV1, ProRes 422 HQ and 4444.
- Converts colour to tagged BT.709 limited range, handling RGB, untagged, full-range and alpha sources.
- Deinterlaces when told to, and refuses a flagged interlaced source until that is decided.
- Scales, pads or crops with SAR and rotation accounted for; conforms variable frame rate; reports cadence.
- Runs two-pass loudness and refuses to compress a mix silently.
- Inspects files into a normalised JSON summary, including faststart, edit lists, VFR and decode damage.
- Verifies outputs against a JSON spec, runs manifests resumably, makes contact sheets, measures CRF ladders.

## Use cases

- Turning a graded ProRes master into web, vertical and upload versions of a commercial.
- Encoding a Blender or Remotion PNG sequence without losing colour or frames.
- Finding why a delivered file looks washed out, will not play on a phone, or ends early.
- Checking a folder of exports against a client's technical specification before sending it.
- Choosing a CRF from measurements when there is a file size cap.

## Install

Requires [Claude Code](https://code.claude.com/docs/en/setup). The commands use the [`skills` CLI](https://github.com/vercel-labs/skills), which needs Node.js 22.20 or newer.

Every project on this machine:

```bash
npx skills add cbevss/claude-ffmpeg-production --agent claude-code --global --yes
```

One project (run in the project root):

```bash
npx skills add cbevss/claude-ffmpeg-production --agent claude-code --yes
```

Without Node.js, clone the repository into your skills folder under the skill's name:

```bash
git clone https://github.com/cbevss/claude-ffmpeg-production.git ~/.claude/skills/ffmpeg-production
```

On Windows PowerShell use `git clone https://github.com/cbevss/claude-ffmpeg-production.git "$HOME\.claude\skills\ffmpeg-production"`. For a single project, clone into `.claude/skills/ffmpeg-production` inside it.

Start a new Claude Code session, or run `/reload-skills`, then type `/ffmpeg-production`.

To update: `npx skills update ffmpeg-production --global`. To remove: `npx skills remove ffmpeg-production --global --agent claude-code`.

To install the whole collection, see [Cinematic Production Director](https://github.com/cbevss/claude-cinematic-production-director).

## Use

Claude loads the skill when a task matches its description, or call it with `/ffmpeg-production` followed by
the task.

```text
/ffmpeg-production make web, 9:16 and ProRes versions of final_master.mov and verify each one
Encode the frames in renders/shot_040 at 24 fps with the mix in audio/shot_040.wav
This MP4 looks washed out compared with my render. Find out why and fix it
Check every file in deliver/ against this spec: 1920x1080, 25 fps, -23 LUFS, under 50 MB
The client needs the 30 second spot under 20 MB. Choose the settings from measurements
Why does this HEVC file not play on an iPhone?
Make a contact sheet of the cut so I can check the captions
```

## Example output

`verify_output.py` on a vertical file made by `encode.py` from the synthetic spot in `examples/`, rendered to
an image by `examples/make_previews.py` (FFmpeg 9.1):

![Verification report with every check passing](assets/previews/verify-report.png)

A contact sheet of the source spot, made by `scripts/thumbs.py`:

![Contact sheet of eight frames of the fictional lamp spot](assets/previews/contact-sheet.jpg)

`scripts/quality_ladder.py` on the advanced example's mezzanine (1280x720, 4 s of flat graphics, x264 slow):

| CRF | kbit/s | SSIM |
|---|---|---|
| 18 | 54 | 0.99867 |
| 23 | 43 | 0.99850 |
| 28 | 31 | 0.99807 |
| 33 | 30 | 0.99766 |

Flat graphics are easy to encode; footage with grain or texture needs far higher bitrates.

## Compatibility

| Item | Status |
|---|---|
| Scripts, presets, examples and previews on Windows 11, FFmpeg 9.1, Python 3.13 | Tested |
| Test suite on Ubuntu 26.04, FFmpeg 8.0.1, Python 3.13 (CI) | Tested |
| macOS, FFmpeg older than 8.0 | Documented, not tested |
| Hardware encoders | Documented, not tested |
| Playback on devices, browsers and platforms | Documented, not tested |

Details and version-sensitive behaviour are in [references/compatibility.md](references/compatibility.md).

## Requirements

To use the guidance: nothing beyond Claude Code.

To run the scripts: Python 3 (tested with 3.13, standard library only) and `ffmpeg` with `ffprobe` on PATH or
in the `FFMPEG` and `FFPROBE` variables (tested with 9.1). The presets need libx264, libx265 and libsvtav1;
`quality_ladder.py --metric vmaf` needs libvmaf; contact sheet labels need the `drawtext` filter.

## Repository structure

```text
SKILL.md                 working manual Claude loads
references/              numbers, workflows, advanced techniques, troubleshooting, QC, compatibility, sources
scripts/encode.py        preset encoder
scripts/probe.py         normalised media summary
scripts/verify_output.py spec checker
scripts/batch.py         manifest runner
scripts/thumbs.py        stills and contact sheets
scripts/quality_ladder.py CRF against quality measurement
scripts/medialib.py      planning logic (no subprocesses)
scripts/ffutil.py        ffmpeg and ffprobe calls
scripts/validate.py      repository validator
templates/               presets, specs, manifest, delivery brief
examples/                source generator, preview builder, three example tiers
tests/                   logic and end-to-end tests
assets/                  banner and preview images
```

## Testing and validation

```bash
python -m pip install -r tests/requirements.txt
python scripts/validate.py
python -m pytest tests -q
```

The logic tests cover rate, geometry, colour and loudness planning, sequence gaps, MP4 box scanning, spec and
manifest rejection, and every script's `--help`. The end-to-end tests encode synthetic media and check colour
tags, a pure green pixel surviving RGB conversion, alpha flattening, gap refusal, truncation detection, spec
pass and fail, batch resume, late audio staying in sync, deinterlacing and frame-aligned metrics. They skip when FFmpeg is absent. CI runs the validator
and the tests on Ubuntu with the distribution's FFmpeg.

Local run on Windows 11 with Python 3.13 and FFmpeg 9.1: 56 passed, 0 failed, 0 skipped. The same suite runs
in CI on Ubuntu with FFmpeg 8.0.1. Not tested: macOS, hardware encoders and playback on real devices.

## Troubleshooting

- `source is flagged interlaced`: pass `--deinterlace frame`, `field`, or `off` for progressive pictures.
- `ffmpeg not found`: add its folder to PATH or set `FFMPEG` and `FFPROBE` to the executables.
- `source is HDR`: tone-map first; see `references/advanced-techniques.md`.
- `sequence has missing frames`: render the listed numbers; do not renumber around the hole.
- `a static gain cannot reach` a loudness target: the mix peaks are too high for it; see `--loudness-mode`.
- `Fontconfig error` lines on Windows while drawing labels: harmless if the labels appear; `--font` avoids guesswork.

## FAQ

**Why not just `-color_primaries bt709`?** In 9.1 it left untagged frames untagged. The `setparams` filter
sets the tags, and `scale` does any conversion.

**Why is my ProRes mezzanine not faststart?** It is a working file, not a progressive download.

**Which CRF should I use?** Start from the preset, measure with `quality_ladder.py`, then look at gradients.

**Can it use my GPU encoder?** You can write a preset for one, but none has been tested here.

**Does it decide loudness targets?** No. It applies and measures the number you give it.

## Known limitations

- SDR BT.709 delivery only; HDR is refused by `encode.py` and covered as a manual recipe.
- One video stream and one audio stream per output; multi-track delivery needs hand-written maps.
- Deinterlacing relies on the stream's interlace flag; unflagged interlaced files and telecine need a manual check.
- MP4 outputs keep the edit list that hides encoder delay; YouTube's page asks for files without one.
- EXR sequences are refused; bake the display transform first.
- `--start` and `--duration` trim the picture source; an external `--audio` file always starts at zero.
- Rendered RGB is tagged BT.709 without re-encoding the sRGB curve.

## Related skills

- [audio-mastering](https://github.com/cbevss/claude-audio-mastering) owns loudness targets, limiting and mix decisions.
- [cinematic-colour-grading](https://github.com/cbevss/claude-cinematic-colour-grading) owns looks, view transforms and LUTs.
- [multi-aspect-ratio-production](https://github.com/cbevss/claude-multi-aspect-ratio-production) owns framing and reframing across shapes.
- [social-media-advertising](https://github.com/cbevss/claude-social-media-advertising) owns placement specifications and limits.
- [visual-quality-assurance](https://github.com/cbevss/claude-visual-quality-assurance) owns frame-level defect analysis.
- [render-optimisation](https://github.com/cbevss/claude-render-optimisation) owns render time.

All skills in the collection: [Cinematic Production Director](https://github.com/cbevss/claude-cinematic-production-director).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md); corrections with a source or a reproducing command are most useful.

If this skill saves you time, a star helps other people find it.

## License

[MIT](LICENSE). All sample media is generated by the repository's scripts. FFmpeg is not bundled and has its
own licence.
