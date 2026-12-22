"""Thin bindings to the ffmpeg and ffprobe executables shared by the tools."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path


class ToolError(RuntimeError):
    """A problem the user can act on; the message says what to do."""


def find_tool(name: str, explicit: str | None = None) -> str:
    """--flag, then the FFMPEG/FFPROBE environment variable, then PATH."""
    candidate = explicit or os.environ.get(name.upper()) or name
    found = shutil.which(candidate)
    if not found:
        raise ToolError(f"{name} not found ({candidate!r}). Install FFmpeg, add it to PATH, "
                        f"or set the {name.upper()} environment variable.")
    return found


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL)
    if check and done.returncode != 0:
        tail = "\n".join(done.stderr.strip().splitlines()[-12:])
        raise ToolError(f"{Path(cmd[0]).stem} failed with exit code {done.returncode}:\n{tail}")
    return done


def probe(path: str | Path, ffprobe: str, extra: list[str] | None = None) -> dict:
    cmd = [ffprobe, "-v", "error", "-of", "json", "-show_format", "-show_streams", *(extra or []), str(path)]
    done = run(cmd)
    return json.loads(done.stdout)


def video_stream(info: dict) -> dict | None:
    """First real video stream (cover art is skipped)."""
    for stream in info.get("streams", []):
        if stream.get("codec_type") == "video" and not stream.get("disposition", {}).get("attached_pic"):
            return stream
    return None


def audio_stream(info: dict) -> dict | None:
    return next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)


def rotation_of(stream: dict) -> int:
    for side in stream.get("side_data_list", []):
        if "rotation" in side:
            return int(round(float(side["rotation"])))
    return 0


def last_json_object(text: str) -> dict:
    """loudnorm prints its JSON block at the end of stderr."""
    start, end = text.rfind("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ToolError("no JSON block in FFmpeg output; is the loudnorm filter available?")
    return json.loads(text[start:end + 1])


def filter_help(ffmpeg: str, name: str) -> str:
    return run([ffmpeg, "-hide_banner", "-h", f"filter={name}"], check=False).stdout


def measure_loudness(path: str | Path, ffmpeg: str) -> dict:
    """Integrated loudness, LRA, true peak and maximum short-term loudness of the first audio stream."""
    cmd = [ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0",
           "-af", "ebur128=peak=true:framelog=verbose", "-loglevel", "verbose", "-f", "null", "-"]
    text = run(cmd).stderr
    result = {"integrated_lufs": None, "lra_lu": None, "true_peak_dbtp": None, "max_short_term_lufs": None}
    short: list[float] = []
    summary = False
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if "Summary:" in line:
            summary = True
        if not summary:
            if " S:" in line and "M:" in line:
                value = line.split(" S:", 1)[1].split()[0]
                try:
                    short.append(float(value))
                except ValueError:
                    pass
            continue
        if stripped.endswith(":") and ":" not in stripped[:-1]:
            section = stripped[:-1]
        elif stripped.startswith("I:") and section == "Integrated loudness":
            result["integrated_lufs"] = _number(stripped)
        elif stripped.startswith("LRA:") and section == "Loudness range":
            result["lra_lu"] = _number(stripped)
        elif stripped.startswith("Peak:") and section == "True peak":
            result["true_peak_dbtp"] = _number(stripped)
    # The first three seconds are not a full short-term window and read near -120.
    valid = [v for v in short if v > -70]
    if valid:
        result["max_short_term_lufs"] = max(valid)
    return result


def _number(line: str) -> float | None:
    try:
        value = float(line.split(":", 1)[1].split()[0])
    except (ValueError, IndexError):
        return None
    return value if value not in (float("-inf"), float("inf")) else None
