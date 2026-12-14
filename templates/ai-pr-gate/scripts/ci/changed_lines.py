"""Helpers: lines added by a PR (BASE...HEAD), read from `git diff -U0`."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def diff_text(base: str) -> str:
    return subprocess.run(
        ["git", "diff", "-U0", "--no-color", "--no-ext-diff", f"{base}...HEAD"],
        check=True, capture_output=True, text=True, errors="replace",
    ).stdout


def added_lines(base: str) -> Iterator[tuple[str, int, str]]:
    """Yield (path, line_number, text) for every line the PR adds."""
    path = ""
    lineno = 0
    for raw in diff_text(base).splitlines():
        if raw.startswith("+++ "):
            path = raw[6:] if raw.startswith("+++ b/") else ""
        elif (m := HUNK.match(raw)):
            lineno = int(m.group(1))
        elif raw.startswith("+") and not raw.startswith("+++") and path:
            yield path, lineno, raw[1:]
            lineno += 1
