#!/usr/bin/env python3
"""Release versioning for Prompt Suite (stdlib only).

Subcommands:
  next   Work out the version to release for HEAD, from the last v<X.Y.Z> tag.
  stamp  Write a version into every versioned file of the working tree.
  notes  Write release notes (changelog sections + commit summary) to stdout.

Version rules (`next`):
  1. HEAD already in a release tag (re-run, or an older commit): skip.
  2. No release tag yet: release VERSION as is.
  3. VERSION is above the last tag (bumped by hand in the merged PR): release VERSION.
  4. Otherwise bump the last tag from the commits since it:
     - Conventional Commits present: breaking change -> major, feat -> minor,
       anything else -> patch.
     - No Conventional Commits: increment the last digit (--fallback, default patch).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
CONVENTIONAL = re.compile(
    r"^(?P<type>[A-Za-z]+)(?:\((?P<scope>[^()\r\n]*)\))?(?P<bang>!)?: +\S"
)
BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE: ", re.MULTILINE)
DEFAULT_MERGE = re.compile(r"^Merge (pull request|branch|remote-tracking branch) ")

BUMPS = ("patch", "minor", "major")

Version = tuple[int, int, int]


def parse_version(text: str) -> Version:
    m = SEMVER.match(text.strip())
    if not m:
        raise ValueError(f"not a X.Y.Z version: {text!r}")
    return int(m[1]), int(m[2]), int(m[3])


def fmt(v: Version) -> str:
    return "{}.{}.{}".format(*v)


def bump(v: Version, kind: str) -> Version:
    major, minor, patch = v
    if kind == "major":
        return major + 1, 0, 0
    if kind == "minor":
        return major, minor + 1, 0
    if kind == "patch":
        return major, minor, patch + 1
    raise ValueError(f"unknown bump: {kind}")


@dataclass(frozen=True)
class Commit:
    sha: str
    subject: str
    body: str
    type: str | None  # Conventional Commit type, lowercased; None if not conventional
    breaking: bool

    @property
    def is_default_merge(self) -> bool:
        return bool(DEFAULT_MERGE.match(self.subject))


def parse_commit(sha: str, message: str) -> Commit:
    subject, _, body = message.strip().partition("\n")
    m = CONVENTIONAL.match(subject)
    ctype = m["type"].lower() if m else None
    breaking = bool(m and m["bang"]) or bool(m and BREAKING_FOOTER.search(body))
    return Commit(sha, subject.strip(), body.strip(), ctype, breaking)


def decide_bump(commits: list[Commit], fallback: str) -> tuple[str, str]:
    """Return (bump, reason)."""
    conventional = [c for c in commits if c.type]
    if not conventional:
        return fallback, f"no Conventional Commits; {fallback} bump (last digit)"
    if any(c.breaking for c in conventional):
        return "major", "breaking change in Conventional Commits"
    if any(c.type == "feat" for c in conventional):
        return "minor", "feat in Conventional Commits"
    return "patch", "Conventional Commits without feat or breaking change"


# --- git -------------------------------------------------------------------


def git(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def release_tags(*extra: str, cwd: Path = ROOT) -> list[tuple[Version, str]]:
    out = git("tag", "--list", "v*", *extra, cwd=cwd).split()
    tags = [(tuple(map(int, m.groups())), t) for t in out if (m := TAG.match(t))]
    return sorted(tags)  # type: ignore[arg-type]


def commits_since(prev_tag: str | None, cwd: Path = ROOT) -> list[Commit]:
    rng = f"{prev_tag}..HEAD" if prev_tag else "HEAD"
    raw = git("log", "--format=%H%x00%B%x1e", rng, cwd=cwd)
    commits = []
    for record in raw.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        sha, _, message = record.partition("\x00")
        commits.append(parse_commit(sha.strip(), message))
    return commits


# --- next ------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    skip: bool
    version: str = ""
    previous: str = ""
    bump: str = ""
    reason: str = ""

    def outputs(self) -> dict[str, str]:
        return {
            "skip": str(self.skip).lower(),
            "version": self.version,
            "tag": f"v{self.version}" if self.version else "",
            "previous": self.previous,
            "bump": self.bump,
            "reason": self.reason,
        }


def plan_release(fallback: str = "patch", cwd: Path = ROOT) -> Plan:
    containing = release_tags("--contains", "HEAD", cwd=cwd)
    if containing:
        return Plan(skip=True, reason=f"HEAD is already released in {containing[0][1]}")

    file_version = parse_version((cwd / "VERSION").read_text())
    merged = release_tags("--merged", "HEAD", cwd=cwd)
    if not merged:
        version, prev, kind, reason = file_version, "", "manual", "first release: VERSION"
    else:
        prev_v, prev = merged[-1]
        if file_version > prev_v:
            version, kind, reason = file_version, "manual", f"VERSION is above {prev}"
        else:
            kind, reason = decide_bump(commits_since(prev, cwd), fallback)
            version = bump(prev_v, kind)

    tag = f"v{fmt(version)}"
    if any(t == tag for _, t in release_tags(cwd=cwd)):
        raise SystemExit(f"error: tag {tag} already exists on another commit")
    return Plan(False, fmt(version), prev, kind, reason)


# --- stamp -----------------------------------------------------------------

STAMPS: list[tuple[str, re.Pattern[str], str]] = [
    ("modules/router/plugin.json", re.compile(r'("version"\s*:\s*")[^"]*(")'), r"\g<1>{v}\g<2>"),
    (
        "modules/router/.claude-plugin/plugin.json",
        re.compile(r'("version"\s*:\s*")[^"]*(")'),
        r"\g<1>{v}\g<2>",
    ),
    (
        "modules/telemetry/prompt_telemetry/__init__.py",
        re.compile(r'^(__version__\s*=\s*")[^"]*(")', re.MULTILINE),
        r"\g<1>{v}\g<2>",
    ),
    (
        "README.md",
        re.compile(r"(img\.shields\.io/badge/release-v)(?:[^-]|--)+(-)"),
        r"\g<1>{badge}\g<2>",
    ),
]


def stamp(version: str, cwd: Path = ROOT) -> list[str]:
    parse_version(version)
    (cwd / "VERSION").write_text(version + "\n")
    changed = ["VERSION"]
    for rel, pattern, template in STAMPS:
        path = cwd / rel
        text = path.read_text()
        repl = template.format(v=version, badge=version.replace("-", "--"))
        new, n = pattern.subn(repl, text, count=1)
        if n != 1:
            raise SystemExit(f"error: no version field found in {rel}")
        path.write_text(new)
        changed.append(rel)
    return changed


# --- notes -----------------------------------------------------------------


def changelog_section(path: Path, version: str) -> str | None:
    """Body of the `## [version]` (or `## version`) section, without its heading."""
    if not path.exists():
        return None
    lines, out, on = path.read_text().splitlines(), [], False
    head = re.compile(rf"^## \[?{re.escape(version)}\]?(\s|$)")
    for line in lines:
        if on and line.startswith("## "):
            break
        if on:
            out.append(line)
        elif head.match(line):
            on = True
    body = "\n".join(out).strip()
    return body or None


GROUPS = [
    ("Breaking changes", lambda c: c.breaking),
    ("Features", lambda c: c.type == "feat"),
    ("Fixes", lambda c: c.type == "fix"),
    ("Other changes", lambda c: True),
]


def commit_summary(commits: list[Commit]) -> str:
    remaining = [c for c in commits if not c.is_default_merge]
    blocks = []
    for title, match in GROUPS:
        picked = [c for c in remaining if match(c)]
        remaining = [c for c in remaining if c not in picked]
        if picked:
            items = "\n".join(f"- {c.subject} ({c.sha[:7]})" for c in picked)
            blocks.append(f"### {title}\n\n{items}")
    return "\n\n".join(blocks) or "_No changes recorded._"


def render_notes(version: str, previous: str, cwd: Path = ROOT) -> str:
    parts = []
    suite = changelog_section(cwd / "CHANGELOG.md", version)
    if suite:
        parts.append(suite)
    parts.append(
        "| Component | Version | Assets |\n|---|---|---|\n"
        f"| Prompt Suite | {version} | `prompt-suite-{version}.zip` (both tools) |\n"
        f"| Prompt Router | {version} | `prompt-router-claude-{version}`, "
        f"`prompt-router-copilot-{version}` (.zip / .tar.gz) |\n"
        f"| Prompt Telemetry | {version} | `prompt_telemetry-{version}` wheel and sdist |"
    )
    for name, rel in (
        ("Prompt Router", "modules/router/CHANGELOG.md"),
        ("Prompt Telemetry", "modules/telemetry/CHANGELOG.md"),
    ):
        section = changelog_section(cwd / rel, version)
        if section:
            parts.append(f"## {name} {version}\n\n{section}")
    since = f" since {previous}" if previous else ""
    parts.append(f"## Commits{since}\n\n{commit_summary(commits_since(previous or None, cwd))}")
    return "\n\n".join(parts) + "\n"


# --- cli -------------------------------------------------------------------


def write_github_output(values: dict[str, str]) -> None:
    target = os.environ.get("GITHUB_OUTPUT")
    if not target:
        return
    with open(target, "a", encoding="utf-8") as fh:
        for k, v in values.items():
            fh.write(f"{k}={v}\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_next = sub.add_parser("next", help="work out the version to release")
    p_next.add_argument("--fallback", choices=BUMPS, default="patch",
                        help="bump without Conventional Commits (default: patch, the last digit)")
    p_stamp = sub.add_parser("stamp", help="write VERSION into all versioned files")
    p_stamp.add_argument("version")
    p_notes = sub.add_parser("notes", help="print release notes")
    p_notes.add_argument("version")
    p_notes.add_argument("--previous", default="", help="previous release tag")
    args = ap.parse_args(argv)

    if args.cmd == "next":
        outputs = plan_release(args.fallback).outputs()
        write_github_output(outputs)
        print(json.dumps(outputs, indent=2))
    elif args.cmd == "stamp":
        for rel in stamp(args.version):
            print(f"stamped {rel}")
    else:
        sys.stdout.write(render_notes(args.version, args.previous))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
