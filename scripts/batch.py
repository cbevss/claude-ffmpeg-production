#!/usr/bin/env python3
"""Run a manifest of encode jobs, verify each result, and resume safely.

    python batch.py manifest.json --dry-run
    python batch.py manifest.json
    python batch.py manifest.json --only hero-vertical --force

Paths in the manifest are relative to the manifest's folder. A job is skipped when
its output exists and the input, the options, the preset and the spec are unchanged
since the last successful run. Results are written to <manifest>.results.json.
Exit codes: 0 all jobs passed, 1 a job failed, 2 the manifest is unusable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import encode  # noqa: E402
import ffutil  # noqa: E402
import medialib as ml  # noqa: E402
import verify_output  # noqa: E402

JOB_KEYS = {"id", "input", "output", "preset", "options", "verify"}
PATH_OPTIONS = {"audio", "presets_file"}
FORBIDDEN_OPTIONS = {"input", "output", "preset", "overwrite", "dry_run", "report", "ffmpeg", "ffprobe",
                     "list_presets"}


def load_manifest(path: Path) -> list[dict]:
    """Merge defaults into jobs and reject anything ambiguous before encoding starts."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list) or not data["jobs"]:
        raise ValueError("manifest needs a non-empty 'jobs' list")
    defaults = data.get("defaults", {})
    jobs, ids, outputs = [], set(), set()
    known = {a.dest for a in encode.build_parser()._actions}
    for number, raw in enumerate(data["jobs"], 1):
        job = {**defaults, **raw, "options": {**defaults.get("options", {}), **raw.get("options", {})}}
        unknown = sorted(set(job) - JOB_KEYS)
        if unknown:
            raise ValueError(f"job {number}: unknown key(s) {', '.join(unknown)}")
        for key in ("id", "input", "output", "preset"):
            if not job.get(key):
                raise ValueError(f"job {number}: missing {key!r}")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", job["id"]) or job["id"] in ids:
            raise ValueError(f"job {number}: id {job['id']!r} is duplicated or not a plain name")
        target = str((path.parent / job["output"]).resolve()).lower()
        if target in outputs:
            raise ValueError(f"job {job['id']}: two jobs write {job['output']}")
        for key in job["options"]:
            dest = key.replace("-", "_")
            if dest not in known or dest in FORBIDDEN_OPTIONS:
                raise ValueError(f"job {job['id']}: unsupported option {key!r}")
        ids.add(job["id"])
        outputs.add(target)
        jobs.append(job)
    return jobs


def option_argv(job: dict, root: Path) -> list[str]:
    argv = ["--preset", job["preset"], "--input", str(root / job["input"]), "--output", str(root / job["output"])]
    for key, value in job["options"].items():
        flag = "--" + key.replace("_", "-")
        if value is True:
            argv.append(flag)
        elif value is not False and value is not None:
            if key.replace("-", "_") in PATH_OPTIONS:
                value = root / value
            argv.append(f"{flag}={value}")
    return argv


def input_stamp(job: dict, root: Path) -> list:
    """Name, size and modification time of every file the job reads."""
    paths = []
    source = root / job["input"]
    if ml.is_sequence_pattern(job["input"]):
        names = [f.name for f in source.parent.iterdir()] if source.parent.is_dir() else []
        paths = [source.parent / (source.name % n) for n in ml.sequence_numbers(source.name, names)]
    else:
        paths = [source]
    if job["options"].get("audio"):
        paths.append(root / job["options"]["audio"])
    return [[p.name, p.stat().st_size, p.stat().st_mtime_ns] for p in paths if p.is_file()]


def job_key(job: dict, root: Path, preset: dict | None, spec: dict | None) -> str:
    blob = json.dumps({"job": job, "inputs": input_stamp(job, root), "preset": preset, "spec": spec}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def run_job(job: dict, root: Path, previous: dict, args) -> dict:
    spec = None
    if job.get("verify"):
        spec = json.loads((root / job["verify"]).read_text(encoding="utf-8"))
        verify_output.validate_spec(spec)
    argv = option_argv(job, root)
    enc = encode.build_parser().parse_args(argv)
    enc.ffmpeg, enc.ffprobe = args.ffmpeg, args.ffprobe
    presets = encode.load_presets(enc.presets_file)
    key = job_key(job, root, presets.get(job["preset"]), spec)
    output = root / job["output"]
    if not args.force and output.is_file() and previous.get("key") == key and previous.get("status") == "passed":
        return {**previous, "status": "passed", "skipped": True}
    planned = encode.plan(enc)
    result = {"id": job["id"], "output": job["output"], "key": key, "notes": planned["notes"],
              "warnings": planned["warnings"], "skipped": False}
    if args.dry_run:
        return {**result, "status": "planned"}
    encode.execute(planned)
    result["status"] = "passed"
    if spec is not None:
        report = verify_output.verify(output, spec, args.ffmpeg, args.ffprobe)
        result["checks_failed"] = [c for c in report["checks"] if not c["ok"]]
        result["status"] = "passed" if report["passed"] else "failed"
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("manifest", type=Path)
    p.add_argument("--only", action="append", help="run only this job id (repeatable)")
    p.add_argument("--force", action="store_true", help="re-encode even when nothing changed")
    p.add_argument("--dry-run", action="store_true", help="plan every job without encoding")
    p.add_argument("--results", type=Path, help="results file (default: <manifest>.results.json)")
    p.add_argument("--ffmpeg")
    p.add_argument("--ffprobe")
    args = p.parse_args(argv)
    try:
        jobs = load_manifest(args.manifest)
        wanted = set(args.only or [])
        missing = wanted - {j["id"] for j in jobs}
        if missing:
            raise ValueError(f"no such job id: {', '.join(sorted(missing))}")
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    root = args.manifest.resolve().parent
    results_path = args.results or args.manifest.with_suffix(".results.json")
    stored: dict = {}
    if results_path.is_file():
        try:
            stored = {r["id"]: r for r in json.loads(results_path.read_text(encoding="utf-8"))["jobs"]}
        except (ValueError, KeyError, TypeError):
            print("warning: ignoring an unreadable results file", file=sys.stderr)
    failed = 0
    for job in jobs:
        if wanted and job["id"] not in wanted:
            continue
        try:
            result = run_job(job, root, stored.get(job["id"], {}), args)
        except (ffutil.ToolError, ValueError, OSError) as exc:
            result = {"id": job["id"], "output": job["output"], "status": "error", "error": str(exc)}
        failed += result["status"] in ("failed", "error")
        label = "skipped (unchanged)" if result.get("skipped") else result["status"]
        print(f"{job['id']:24} {label}")
        if result.get("error"):
            print(f"    {result['error']}")
        if not result.get("skipped"):
            for line in result.get("notes", []) if args.dry_run else []:
                print(f"    note: {line}")
            for line in result.get("warnings", []):
                print(f"    warning: {line}")
        for check in result.get("checks_failed", []):
            print(f"    {check['check']}: expected {check['expected']}, got {check['actual']}")
        stored[job["id"]] = result
        if not args.dry_run:
            ordered = [stored[j["id"]] for j in jobs if j["id"] in stored]
            results_path.write_text(json.dumps({"jobs": ordered}, indent=2) + "\n", encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
