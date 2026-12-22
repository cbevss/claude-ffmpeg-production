# Advanced techniques

## 1. HDR to SDR

`encode.py` refuses HDR sources on purpose: tone mapping is a picture decision. A starting chain, run here on
a synthetic PQ clip (it needs `zscale`, which not every build includes):

```bash
ffmpeg -i hdr.mp4 -vf "zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=limited,format=yuv420p" -c:v libx264 -crf 18 -preset slow sdr.mp4
```

`npl` is the nominal peak used to scale linear light; `tonemap` offers `hable`, `mobius`, `reinhard`, `clip`
and others. Raising `npl` darkens the result. Review on an SDR screen with the grader; a delivery-critical
SDR version is better graded than mapped (cinematic-colour-grading).

## 2. Fixing wrong labels without re-encoding

```bash
ffmpeg -i in.mp4 -c copy -bsf:v h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1:video_full_range_flag=0 -movflags +faststart out.mp4
```

Use `hevc_metadata` for HEVC. The numbers are the H.273 code points (1 is BT.709). This is right only when
the pixels already are BT.709 limited and merely unlabelled. If they were converted with BT.601, labelling
them 709 cements the error: re-encode from the source instead.

## 3. Converting other primaries

FFmpeg 9.1's `scale` filter takes `in_primaries` / `out_primaries`, which `encode.py` uses for BT.2020 or
P3 SDR sources. On builds without those options use `zscale` with all input properties stated
(`pin`, `tin`, `min`, `rin`). `zscale` cannot take an RGB matrix on YUV input; convert the format first.

## 4. Two-pass and capped quality

```bash
ffmpeg -y -i in.mov -c:v libx264 -b:v 5M -preset slow -pass 1 -passlogfile p -an -f null -
ffmpeg -i in.mov -c:v libx264 -b:v 5M -preset slow -pass 2 -passlogfile p -c:a aac -b:a 192k out.mp4
```

Both passes must use the same filters, frame rate and GOP settings. `-passlogfile` keeps parallel jobs from
overwriting each other's statistics. libx265 accepted `-pass` in 9.1. Short clips hit average bitrate
targets poorly, so verify the size rather than trusting the number. For "constant quality but never above
X", use CRF with `-maxrate` and `-bufsize`.

## 5. Keyframes for streaming and cutting

`-g N` sets the maximum interval; scene cuts can add more. To force an exact grid (renditions of one
ladder must align):

```bash
-force_key_frames "expr:gte(t,n_forced*2)"
```

Forcing very frequent key frames costs compression. For HLS, Apple's specification asks for key frames every
two seconds and segments that start on an IDR frame.

## 6. Quality metrics that mean something

```bash
ffmpeg -i encoded.mp4 -i reference.mov -lavfi "[0:v]settb=1/25,setpts=N,format=yuv420p[a];[1:v]settb=1/25,setpts=N,format=yuv420p[b];[a][b]libvmaf" -f null -
```

The first input is the distorted file, the second the reference. Same size, rate, pixel format and frame
count are required. Re-stamping matters: with an MKV reference and an MP4 encode of a 720p30 test pattern,
the unaligned comparison reported VMAF 77.4 and PSNR 30.0 dB; aligned, the same files scored 98.2 and
49.8 dB. VMAF is trained on natural video at typical viewing distances and says little about banding in flat
gradients; look at those.

## 7. AV1 film grain

SVT-AV1 can remove grain, encode the clean picture and have the decoder resynthesise it:
`-svtav1-params tune=0:film-grain=8`. The SVT-AV1 documentation suggests about 8 for normal live action and
10 to 15 for heavy grain. It changes the grain texture, so it needs sign-off. Not for noise-free renders.

## 8. Alpha

- Edit and composite hand-off: ProRes 4444 in MOV.
- Browser overlay: VP9 in WebM, `-c:v libvpx-vp9 -pix_fmt yuva420p`. FFmpeg's native VP9 decoder reports
  `yuv420p` with an `alpha_mode` tag; put `-c:v libvpx-vp9` before `-i` to decode the alpha.
- Know whether RGB is premultiplied. Unpremultiplied footage composited as premultiplied gives bright
  fringes; `premultiply` and `unpremultiply` convert.

## 9. Hardware encoders

NVENC, Quick Sync, AMF and VideoToolbox are much faster and usually less efficient at the same quality, and
their quality options differ (`-cq`, `-global_quality`, `-qp`). Nothing here tested them. For final
deliveries of short commercials, software encoding costs minutes and is reproducible across machines.

## 10. Reproducibility

Record the FFmpeg version and the full command (`--report` does). `-map_metadata -1` removes inherited tags.
Bit-exact output across different builds or thread counts is not guaranteed; compare with `framemd5` only
for lossless codecs, and compare lossy files with metrics.
