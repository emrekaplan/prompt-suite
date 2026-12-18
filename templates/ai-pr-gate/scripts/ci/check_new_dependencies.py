#!/usr/bin/env python3
"""Fail if the PR adds a direct Python dependency not listed in .ci/approved-dependencies.toml.

Defends against hallucinated or typosquatted package names. Offline and deterministic: the human
approver does the registry check. Scans every tools/*/pyproject.toml. Exit: 0 ok, 1 unapproved, 2 error.
"""

from __future__ import annotations

import os

import argparse
import re
import subprocess
import sys
import tomllib
from pathlib import Path

APPROVALS = Path(os.environ.get("GATE_CONFIG", ".ci")) / "approved-dependencies.toml"
REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def git_show(rev: str, path: str) -> str | None:
    r = subprocess.run(["git", "show", f"{rev}:{path}"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def pyproject_files(rev: str) -> list[str]:
    out = subprocess.run(["git", "ls-tree", "-r", "--name-only", rev],
                         check=True, capture_output=True, text=True).stdout
    return [p for p in out.splitlines() if p == "pyproject.toml" or p.endswith("/pyproject.toml")]


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def python_deps(text: str | None) -> set[str]:
    if text is None:
        return set()
    data = tomllib.loads(text)
    reqs: list[str] = list(data.get("project", {}).get("dependencies", []))
    for group in data.get("project", {}).get("optional-dependencies", {}).values():
        reqs += group
    for group in data.get("dependency-groups", {}).values():
        reqs += [r for r in group if isinstance(r, str)]
    reqs += data.get("build-system", {}).get("requires", [])
    names: set[str] = set()
    for req in reqs:
        m = REQ_NAME.match(req)
        if not m:
            raise ValueError(f"cannot parse requirement {req!r}")
        names.add(normalize(m.group(1)))
    return names


def collect(rev: str) -> set[str]:
    deps: set[str] = set()
    for p in pyproject_files(rev):
        deps |= python_deps(git_show(rev, p))
    return deps


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    try:
        base, head = collect(args.base), collect("HEAD")
        approvals = tomllib.loads(APPROVALS.read_text(encoding="utf-8")) if APPROVALS.exists() else {}
    except Exception as exc:  # any failure must fail closed
        print(f"::error::check_new_dependencies internal error (fail-closed): {exc}")
        return 2
    approved = {normalize(e["name"]) for e in approvals.get("python", [])}
    missing = sorted((head - base) - approved)
    if missing:
        print("::error::New direct dependencies need human approval in .ci/approved-dependencies.toml:")
        for m in missing:
            print(f"  - {m}  (verify it exists on PyPI, the publisher, and that it is not a typo)")
        return 1
    print("No unapproved new direct dependencies.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
