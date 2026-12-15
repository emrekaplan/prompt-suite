"""Cross-platform stdlib clipboard write helper with a short timeout."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

WINDOWS_OPT_IN_ENV = "PROMPT_CLIPBOARD_WINDOWS"
WINDOWS_OFF_MSG = (
    f"clipboard is off on Windows by default (managed clients block powershell.exe and clip.exe); "
    f"set {WINDOWS_OPT_IN_ENV}=1 to enable it"
)


def _windows_enabled() -> bool:
    return os.environ.get(WINDOWS_OPT_IN_ENV, "").strip().lower() in ("1", "true", "yes", "on")


class ClipboardError(RuntimeError):
    """Raised when no clipboard tool is available or writing fails."""


def _write_cmd() -> list[str] | None:
    if sys.platform == "darwin":
        return ["pbcopy"] if shutil.which("pbcopy") else None
    if sys.platform == "win32":
        return ["clip"] if _windows_enabled() else None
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
        raise ClipboardError(WINDOWS_OFF_MSG if sys.platform == "win32" and not _windows_enabled() else "no clipboard utility found (need pbcopy, wl-copy, xclip, or xsel)")
    try:
        proc = subprocess.run(cmd, input=text, capture_output=True, text=True, check=False, timeout=3)
    except subprocess.TimeoutExpired as e:
        raise ClipboardError(f"clipboard write timed out ({cmd[0]})") from e
    if proc.returncode != 0:
        raise ClipboardError(f"clipboard write failed ({cmd[0]}): {proc.stderr.strip()}")
