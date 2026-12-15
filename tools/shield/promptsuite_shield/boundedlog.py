# Vendored from tools/_shared/boundedlog.py. Edit that file, then run `python tools/_shared/sync.py`.
"""Bounded, best-effort, owner-only (0600) append-only text logs such as `errors.log`.

`append_line` caps each line and trims the file to its newest half once it passes
`MAX_BYTES`, so a failing hook can never grow a log without limit. `tail_lines` reads
only the end of the file, so reading recent errors stays cheap however big the file was.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

MAX_BYTES = 64 * 1024
MAX_LINE = 1000


def append_line(path: Path, line: str, *, max_bytes: int = MAX_BYTES) -> None:
    """Append one whitespace-collapsed line, then trim the file if it exceeds `max_bytes`."""
    data = (" ".join(line.split())[:MAX_LINE] + "\n").encode("utf-8", "replace")
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        if sys.platform != "win32":
            os.fchmod(fd, 0o600)
        size = os.fstat(fd).st_size
        os.write(fd, data)
    finally:
        os.close(fd)
    if size + len(data) > max_bytes:
        _trim(path, max_bytes // 2)


def _trim(path: Path, keep: int) -> None:
    """Keep roughly the newest `keep` bytes (whole lines); a lost race only drops old lines."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tail = path.read_bytes()[-keep:].split(b"\n", 1)[-1]
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(tail)
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def tail_lines(path: Path, limit: int, *, window: int = MAX_BYTES * 2) -> list[str]:
    """Return the last `limit` non-blank lines, reading at most `window` bytes from the end."""
    if limit <= 0:
        return []
    try:
        with open(path, "rb") as handle:
            start = max(0, handle.seek(0, os.SEEK_END) - window)
            handle.seek(start)
            raw = handle.read()
    except OSError:
        return []
    lines = raw.decode("utf-8", "replace").splitlines()
    if start > 0:
        lines = lines[1:]  # the first line may be cut in half
    return [ln for ln in lines if ln.strip()][-limit:]
