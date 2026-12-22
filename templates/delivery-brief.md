# Delivery brief

Fill one row per file the client or platform receives. Turn each row into a spec JSON
(see spec-web-h264.json) before encoding, so that acceptance is checked, not eyeballed.

## Source

| Question | Answer |
|---|---|
| Master file or image sequence (codec, size, frame rate) | |
| Colour of the master (primaries, transfer, matrix, range) | |
| Audio master (sample rate, bit depth, channels, measured LUFS and dBTP) | |
| Alpha channel needed downstream | |
| Exact duration in frames | |

## Deliverables

| Id | Destination | Container and codec | Size and fit | Frame rate | Loudness / peak | Size or bitrate limit | Spec file |
|---|---|---|---|---|---|---|---|
| | | | | | | | |

## Sign-off

| Check | Who | Date |
|---|---|---|
| Every file passes verify_output.py | | |
| Contact sheet of each file reviewed (framing, captions, first and last frame) | | |
| One file per codec played on a real target device | | |
| Audio listened to from start to end | | |
