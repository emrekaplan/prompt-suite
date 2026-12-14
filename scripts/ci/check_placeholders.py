#!/usr/bin/env python3
"""Fail if harness files still contain unresolved design-doc placeholders like <SHA> or <VERSION>."""

from __future__ import annotations

import re
import subprocess
import sys

PATTERN = re.compile(r"<(SHA|VERSION|sha256|CURRENT_BASELINE|owner|pkg)>")
ROOTS = (".github/", ".ci/", "scripts/ci/", "AGENTS.md")


def main() -> int:
    files = subprocess.run(["git", "ls-files"], check=True, capture_output=True, text=True).stdout.splitlines()
    hits: list[str] = []
    for f in files:
        if not f.startswith(ROOTS) or "/tests/" in f or f.endswith("check_placeholders.py"):
            continue
        try:
            text = open(f, encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if PATTERN.search(line):
                hits.append(f"{f}:{n}: {line.strip()}")
    if hits:
        print("::error::Unresolved placeholders:\n" + "\n".join(hits))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
