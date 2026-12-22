#!/usr/bin/env python3
"""Validate the structure of this skill.

Standard library only. PyYAML is used for the frontmatter when it is installed;
otherwise a strict built-in parser handles the subset this skill uses.

Usage:
    python scripts/validate.py           report problems, exit 1 if any are errors
    python scripts/validate.py --json    the same report as JSON
    python scripts/validate.py --strict  treat warnings as errors

Run it from anywhere: paths are resolved from this file. In a clone of the
repository it also checks the README, changelog, licence, workflows and sources.
In an installed copy (no README.md next to SKILL.md) it checks the skill files only.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SPEC_FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SEMVER_RE = re.compile(r"\d+\.\d+\.\d+")
SKILL_DIRS = ("references", "scripts", "templates", "examples", "assets")
REPO_REQUIRED = (
    "SKILL.md", "README.md", "LICENSE", "CHANGELOG.md", "CONTRIBUTING.md", ".gitignore",
    "references/sources.md", "scripts/validate.py", ".github/workflows/validate.yml",
)
README_SECTIONS = (
    "What it does", "Use cases", "Install", "Use", "Example output", "Compatibility",
    "Requirements", "Repository structure", "Testing and validation", "Troubleshooting",
    "FAQ", "Known limitations", "Related skills", "Contributing", "License",
)
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache", "dist", "out", "build"}
TEXT_SUFFIXES = {
    ".md", ".py", ".sh", ".ps1", ".json", ".yml", ".yaml", ".toml", ".cfg", ".ini", ".txt", ".csv", ".tsv",
    ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".html", ".css", ".svg", ".xml", ".glsl", ".frag", ".vert",
    ".wgsl", ".osl", ".cube", ".edl", ".srt", ".vtt", ".gltf", ".lock", ".gitignore", ".gitattributes", "",
}
BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".webm", ".mov", ".wav", ".mp3", ".ogg", ".flac",
    ".exr", ".hdr", ".blend", ".glb", ".bin", ".pdf", ".ico", ".npy", ".npz",
}
MAX_FILE_BYTES = 5_000_000
WARN_FILE_BYTES = 2_000_000

SECRET_PATTERNS = {
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})",
    "AWS access key": r"\bAKIA[0-9A-Z]{16}\b",
    "API key": r"\bsk-[A-Za-z0-9_-]{20,}",
    "Slack token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "Google API key": r"\bAIza[0-9A-Za-z_-]{35}",
}
PLACEHOLDER_USERS = r"(?:you|your-?name|user(?:name)?|me|name|runner|public|default|shared|example|someone)"
LOCAL_PATH_RE = re.compile(
    r"(?i)(?:\b[a-z]:[\\/]+users[\\/]+(?!" + PLACEHOLDER_USERS + r"\b)[a-z0-9][\w.-]*"
    r"|(?<![\w.])/(?:home|Users)/(?!" + PLACEHOLDER_USERS + r"\b)[a-z0-9][\w.-]*/)"
)
EMAIL_RE = re.compile(r"\b[\w.+-]+@(?!example\.|users\.noreply\.github\.com)[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|io|dev|ai|co)\b")
UNFINISHED_RE = re.compile(r"\b(?:TODO|FIXME|TBD|XXX)\b|lorem ipsum|@@[A-Z_]+@@", re.I)
UNFINISHED_CASED = re.compile(r"\b(?:TODO|FIXME|TBD|XXX)\b|[Ll]orem ipsum|@@[A-Z_]+@@")
ASSISTANT_CREDIT_RE = re.compile(
    r"Generated with \[?Claude|Co-Authored-By:\s*Claude|noreply@anthropic\.com|\U0001F916", re.I
)

errors: list[str] = []
warnings: list[str] = []


def error(path: str, message: str) -> None:
    errors.append(f"{path}: {message}")


def warn(path: str, message: str) -> None:
    warnings.append(f"{path}: {message}")


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def list_files() -> list[Path]:
    """Tracked and untracked-but-not-ignored files in a clone; every file in an installed copy."""
    git = shutil.which("git")
    if git and (ROOT / ".git").exists():
        done = subprocess.run([git, "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, capture_output=True)
        if done.returncode == 0:
            names = sorted({n for n in done.stdout.decode("utf-8").split("\0") if n})
            return [ROOT / n for n in names if (ROOT / n).is_file()]
    return [
        p for p in sorted(ROOT.rglob("*"))
        if p.is_file() and not SKIP_DIRS & set(p.relative_to(ROOT).parts)
    ]


def parse_frontmatter_builtin(block: str) -> dict:
    """Parse the flat `key: value` subset, plus one nested mapping level, used by this skill."""
    data: dict = {}
    parent = None
    for number, raw in enumerate(block.split("\n"), 2):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if "\t" in raw[:indent + 1]:
            raise ValueError(f"line {number}: tab used for indentation")
        key, sep, value = raw.strip().partition(":")
        if not sep or not re.fullmatch(r"[A-Za-z0-9_-]+", key):
            raise ValueError(f"line {number}: expected 'key: value'")
        value = value.strip()
        if value[:1] in ("|", ">", "[", "{", "&", "*", "!"):
            raise ValueError(f"line {number}: install PyYAML to validate this YAML construct")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1].replace('\\"', '"') if value[0] == '"' else value[1:-1].replace("''", "'")
        elif value and (": " in value or " #" in value):
            raise ValueError(f"line {number}: quote this value; an unquoted ': ' or ' #' changes its meaning")
        if indent == 0:
            parent = None
            if value == "":
                data[key] = {}
                parent = key
            else:
                data[key] = value
        elif parent is not None:
            data[parent][key] = value
        else:
            raise ValueError(f"line {number}: unexpected indentation")
    return data


def parse_frontmatter(block: str) -> dict:
    try:
        import yaml  # type: ignore
    except ImportError:
        return parse_frontmatter_builtin(block)
    loaded = yaml.safe_load(block)
    if not isinstance(loaded, dict):
        raise ValueError("frontmatter is not a mapping")
    return loaded


def mentioned_paths(text: str) -> set[str]:
    """Root-relative paths such as references/foo.md or scripts/bar.py named in prose or code."""
    found = set()
    pattern = r"(?<![\w/.-])(?:\$\{CLAUDE_SKILL_DIR\}/)?((?:%s)/[A-Za-z0-9_./-]*[A-Za-z0-9_/])" % "|".join(SKILL_DIRS)
    for match in re.finditer(pattern, text):
        found.add(match.group(1).rstrip("/"))
    return found


def check_skill(files: list[Path], repo_mode: bool) -> dict:
    path = ROOT / "SKILL.md"
    if not path.is_file():
        error("SKILL.md", "missing")
        return {}
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        error("SKILL.md", "starts with a byte order mark; the opening --- must be the first bytes of the file")
    text = read_text(path)
    match = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not match:
        error("SKILL.md", "frontmatter must open with --- on the first line and close with --- on its own line")
        return {}
    try:
        meta = parse_frontmatter(match.group(1))
    except Exception as problem:  # yaml.YAMLError or ValueError
        error("SKILL.md", f"frontmatter does not parse: {problem}")
        return {}
    body = match.group(2)

    unknown = set(meta) - SPEC_FIELDS
    if unknown:
        error("SKILL.md", f"fields outside the Agent Skills specification: {sorted(unknown)}")

    name = meta.get("name")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or len(name) > 64:
        error("SKILL.md", f"name {name!r} must be 1-64 lowercase letters, digits and single hyphens")
    elif ROOT.name not in (name, f"claude-{name}"):
        warn("SKILL.md", f"folder is {ROOT.name!r}; an installed skill folder should be named {name!r}")

    description = meta.get("description")
    if not isinstance(description, str) or not description.strip():
        error("SKILL.md", "description is required")
    else:
        if len(description) > 1024:
            error("SKILL.md", f"description is {len(description)} characters; the specification allows 1024")
        elif len(description) > 500:
            warn("SKILL.md", f"description is {len(description)} characters; skill listings truncate long descriptions")
        if re.search(r"[<>]", description):
            error("SKILL.md", "description must not contain angle brackets")

    compatibility = meta.get("compatibility")
    if compatibility is not None and (not isinstance(compatibility, str) or not 1 <= len(compatibility) <= 500):
        error("SKILL.md", "compatibility must be a string of 1-500 characters")

    metadata = meta.get("metadata") or {}
    if not isinstance(metadata, dict) or any(not isinstance(v, str) for v in metadata.values()):
        error("SKILL.md", "metadata must map string keys to string values (quote numbers and versions)")
        metadata = {}
    version = metadata.get("version")
    if not isinstance(version, str) or not SEMVER_RE.fullmatch(version):
        error("SKILL.md", "metadata.version must be a quoted semantic version such as \"1.0.0\"")

    if meta.get("license") != "MIT":
        error("SKILL.md", "license must be MIT")
    licence_file = ROOT / "LICENSE"
    if licence_file.is_file() and "MIT License" not in read_text(licence_file):
        error("LICENSE", "does not contain the MIT License text")
    elif repo_mode and not licence_file.is_file():
        error("LICENSE", "missing")

    lines = body.count("\n") + 1
    if not body.strip():
        error("SKILL.md", "body is empty")
    if lines > 500:
        error("SKILL.md", f"body is {lines} lines; keep SKILL.md under 500 and move detail into references/")
    elif lines > 300:
        warn("SKILL.md", f"body is {lines} lines; consider moving detail into references/")

    named = mentioned_paths(body)
    for target in sorted(named):
        if not (ROOT / target).exists():
            error("SKILL.md", f"refers to {target}, which does not exist")
    for file in files:
        name_ = rel(file)
        if name_.startswith("references/") and not any(name_ == t or name_.startswith(t + "/") for t in named):
            error("SKILL.md", f"never points to {name_}; say when to read it")
    return {"name": name, "version": version}


def iter_prose(text: str):
    """Yield (line number, line) outside code fences; yield (number, None) for an unclosed fence."""
    fence = None
    opened = 0
    for number, line in enumerate(text.split("\n"), 1):
        mark = re.match(r"\s*(`{3,}|~{3,})(.*)", line)
        if mark:
            if fence is None:
                fence, opened = mark.group(1), number
            elif mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) and not mark.group(2).strip():
                fence = None
            continue
        if fence is None:
            yield number, line
    if fence is not None:
        yield opened, None


def check_markdown(files: list[Path], repo_mode: bool) -> None:
    for path in (p for p in files if p.suffix == ".md"):
        name = rel(path)
        text = read_text(path)
        if path.name == "SKILL.md":
            text = re.sub(r"\A---\n.*?\n---\n", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
        titles = 0
        for number, line in iter_prose(text):
            if line is None:
                error(name, f"line {number}: code fence is never closed")
                continue
            if re.match(r"# \S", line):
                titles += 1
            for target in re.findall(r"\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", re.sub(r"`[^`]*`", "", line)):
                if re.match(r"(?:https?:|mailto:|#)", target):
                    if target.startswith("http:") and "localhost" not in target and "127.0.0.1" not in target:
                        warn(name, f"line {number}: link is not https: {target}")
                    continue
                file_part = urllib.parse.unquote(target).partition("#")[0]
                resolved = (path.parent / file_part).resolve()
                if not resolved.exists():
                    error(name, f"line {number}: broken link {target}")
                elif ROOT.resolve() not in (resolved, *resolved.parents):
                    error(name, f"line {number}: link leaves the skill folder: {target}")
        if titles != 1 and not name.startswith(".github/"):
            warn(name, f"expected one top-level heading, found {titles}")
    if repo_mode and (ROOT / "README.md").is_file():
        present = {h.strip() for h in re.findall(r"^## (.+)$", read_text(ROOT / "README.md"), re.M)}
        for section in README_SECTIONS:
            if section not in present:
                error("README.md", f"missing section '## {section}'")


def node_major(node: str | None) -> int:
    if not node:
        return 0
    done = subprocess.run([node, "--version"], capture_output=True, text=True)
    found = re.match(r"v(\d+)", done.stdout.strip())
    return int(found.group(1)) if found else 0


def check_code(files: list[Path]) -> None:
    node, bash = shutil.which("node"), shutil.which("bash")
    # Node 23+ detects ES module syntax in plain .js files; older versions would report false errors.
    js_suffixes = (".mjs", ".cjs", ".js") if node_major(node) >= 23 else (".mjs", ".cjs")
    try:
        import yaml  # type: ignore
    except ImportError:
        yaml = None
    for path in files:
        name = rel(path)
        suffix = path.suffix.lower()
        try:
            if suffix == ".py":
                ast.parse(read_text(path), filename=name)
            elif suffix == ".json" and not path.name.startswith("tsconfig"):
                json.loads(read_text(path))
            elif suffix in (".yml", ".yaml") and yaml is not None:
                yaml.safe_load(read_text(path))
            elif suffix in js_suffixes and node:
                done = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
                if done.returncode:
                    error(name, "JavaScript syntax: " + (done.stderr.strip().splitlines() or ["unknown"])[-1])
            elif suffix == ".sh" and bash:
                done = subprocess.run([bash, "-n"], input=path.read_bytes().replace(b"\r\n", b"\n"), capture_output=True)
                if done.returncode:
                    error(name, "shell syntax: " + done.stderr.decode("utf-8", "replace").strip())
        except SyntaxError as problem:
            error(name, f"Python syntax: {problem.msg} (line {problem.lineno})")
        except ValueError as problem:
            error(name, f"does not parse: {problem}")
        except Exception as problem:  # yaml.YAMLError
            error(name, f"does not parse: {problem}")


def check_hygiene(files: list[Path]) -> None:
    for path in files:
        name = rel(path)
        size = path.stat().st_size
        suffix = path.suffix.lower()
        if size > MAX_FILE_BYTES:
            error(name, f"is {size / 1e6:.1f} MB; keep files under {MAX_FILE_BYTES / 1e6:.0f} MB")
        elif size > WARN_FILE_BYTES:
            warn(name, f"is {size / 1e6:.1f} MB; optimise it if you can")
        if suffix in BINARY_SUFFIXES:
            if size == 0:
                error(name, "empty file")
            continue
        if suffix not in TEXT_SUFFIXES and path.name not in ("LICENSE", "Makefile", "Dockerfile"):
            warn(name, "unexpected file type")
            continue
        raw = path.read_bytes()
        if not raw.strip():
            error(name, "empty file")
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            error(name, "is not UTF-8 text")
            continue
        if name == "scripts/validate.py":
            continue
        line_of = lambda found: text[:found.start()].count("\n") + 1  # noqa: E731
        for label, pattern in SECRET_PATTERNS.items():
            if found := re.search(pattern, text):
                error(name, f"line {line_of(found)}: possible {label}")
        if found := LOCAL_PATH_RE.search(text):
            error(name, f"line {line_of(found)}: private local path {found.group(0)!r}")
        if found := EMAIL_RE.search(text):
            error(name, f"line {line_of(found)}: email address {found.group(0)!r}")
        if found := ASSISTANT_CREDIT_RE.search(text):
            error(name, f"line {line_of(found)}: assistant attribution {found.group(0)!r}")
        if found := UNFINISHED_CASED.search(text):
            error(name, f"line {line_of(found)}: unfinished marker {found.group(0)!r}")


def check_repo(info: dict) -> None:
    for required in REPO_REQUIRED:
        if not (ROOT / required).is_file():
            error(required, "missing")
    changelog = ROOT / "CHANGELOG.md"
    version = info.get("version")
    if changelog.is_file() and version and f"## [{version}]" not in read_text(changelog):
        error("CHANGELOG.md", f"no '## [{version}]' entry for the version in SKILL.md")
    sources = ROOT / "references" / "sources.md"
    if sources.is_file():
        text = read_text(sources)
        urls = set(re.findall(r"https://[^\s)|>\]]+", text))
        if len(urls) < 8:
            error("references/sources.md", f"only {len(urls)} https sources recorded; list at least 8")
        if not re.search(r"\b20\d{2}-\d{2}-\d{2}\b", text):
            error("references/sources.md", "record the date each source was checked (YYYY-MM-DD)")
        if re.search(r"http://(?!localhost|127\.0\.0\.1)", text):
            error("references/sources.md", "sources must use https")
    for workflow in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
        name, text = rel(workflow), read_text(workflow)
        if not re.search(r"^permissions:\n  contents: read\n(?!  )", text, re.M):
            error(name, "top-level permissions must be exactly 'contents: read'")
        if "pull_request_target" in text:
            error(name, "pull_request_target runs untrusted code with elevated permissions")
        for use in re.findall(r"uses:\s*(\S+)", text):
            if not use.startswith("./") and not re.search(r"@[0-9a-f]{40}$", use):
                error(name, f"action is not pinned to a commit SHA: {use}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate this skill's structure.")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--strict", action="store_true", help="treat warnings as errors")
    args = parser.parse_args()

    files = list_files()
    repo_mode = (ROOT / "README.md").is_file()
    info = check_skill(files, repo_mode)
    check_markdown(files, repo_mode)
    check_code(files)
    check_hygiene(files)
    if repo_mode:
        check_repo(info)

    failed = bool(errors) or (args.strict and bool(warnings))
    if args.json:
        print(json.dumps({
            "skill": info.get("name"), "version": info.get("version"),
            "mode": "repository" if repo_mode else "installed", "files": len(files),
            "errors": errors, "warnings": warnings, "ok": not failed,
        }, indent=2))
    else:
        for line in errors:
            print(f"ERROR  {line}")
        for line in warnings:
            print(f"warn   {line}")
        mode = "repository" if repo_mode else "installed copy"
        print(f"{len(errors)} error(s), {len(warnings)} warning(s) in {len(files)} files ({mode})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
