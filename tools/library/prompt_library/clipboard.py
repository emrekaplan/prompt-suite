"""Cross-platform stdlib clipboard write helper with a short timeout."""

from __future__ import annotations

import shutil
import subprocess
import sys


class ClipboardError(RuntimeError):
    """Raised when no clipboard tool is available or writing fails."""


def _write_cmd() -> list[str] | None:
    if sys.platform == "darwin":
        return ["pbcopy"] if shutil.which("pbcopy") else None
    if sys.platform == "win32":
        return ["clip"]
    for cmd in (
        ["wl-copy"],
        ["xclip", "-selection", "clipboard", "-i"],
        ["xsel", "--clipboard", "--input"],
    ):
        if shutil.which(cmd[0]):
            return cmd
    return None


def write_clipboard(text: str) -> None:
    """Copy UTF-8 text to the system clipboard."""
    cmd = _write_cmd()
    if cmd is None:
        raise ClipboardError("no clipboard utility found (need pbcopy, wl-copy, xclip, or xsel)")
    try:
        proc = subprocess.run(cmd, input=text, capture_output=True, text=True, check=False, timeout=3)
    except subprocess.TimeoutExpired as e:
        raise ClipboardError(f"clipboard write timed out ({cmd[0]})") from e
    if proc.returncode != 0:
        raise ClipboardError(f"clipboard write failed ({cmd[0]}): {proc.stderr.strip()}")
