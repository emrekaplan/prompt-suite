#!/usr/bin/env python3
"""Fail if any workflow `uses:` reference is not pinned to a 40-char commit SHA (local ./ refs are fine)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)")
SHA = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def main() -> int:
    bad: list[str] = []
    files = sorted(Path(".github/workflows").glob("*.y*ml")) + sorted(Path(".github/actions").glob("**/action.y*ml"))
    for path in files:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            m = USES.match(line)
            if m and not m.group(1).startswith("./") and not SHA.match(m.group(1)):
                bad.append(f"{path}:{n}: {m.group(1)}")
    if bad:
        print("::error::Actions must be pinned to a full commit SHA:\n" + "\n".join(bad))
        return 1
    print(f"All action references pinned ({len(files)} files).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
