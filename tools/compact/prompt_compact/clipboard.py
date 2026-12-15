# Vendored from tools/_shared/clipboard.py. Edit that file, then run `python tools/_shared/sync.py`.
"""Cross-platform stdlib clipboard read/write helpers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys


class ClipboardError(RuntimeError):
    """Raised when no clipboard tool is available or a clipboard command fails."""


def _clip_exe() -> str:
    """Windows' own clip.exe by absolute path: no PATH lookup, no PowerShell."""
    root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    return os.path.join(root, "System32", "clip.exe")


def _read_windows() -> str:
    """Read the Windows clipboard with tkinter (stdlib): no subprocess, no PowerShell."""
    try:
        import tkinter
    except ImportError as e:
        raise ClipboardError("clipboard read needs tkinter on Windows (python.org installers include it)") from e
    try:
        root = tkinter.Tk()
        root.withdraw()
        try:
            return str(root.clipboard_get())
        finally:
            root.destroy()
    except tkinter.TclError as e:
        raise ClipboardError(f"clipboard read failed: {e}") from e


def _read_cmd() -> list[str] | None:
    if sys.platform == "darwin":
        return ["pbpaste"] if shutil.which("pbpaste") else None
    for cmd in (
        ["wl-paste", "--no-newline"],
        ["xclip", "-selection", "clipboard", "-o"],
        ["xsel", "--clipboard", "--output"],
    ):
        if shutil.which(cmd[0]):
            return cmd
    return None


def _write_cmd() -> list[str] | None:
    if sys.platform == "darwin":
        return ["pbcopy"] if shutil.which("pbcopy") else None
    if sys.platform == "win32":
        return [_clip_exe()]
    for cmd in (
        ["wl-copy"],
        ["xclip", "-selection", "clipboard", "-i"],
        ["xsel", "--clipboard", "--input"],
    ):
        if shutil.which(cmd[0]):
            return cmd
    return None


def read_clipboard() -> str:
    """Read UTF-8 text from the system clipboard."""
    if sys.platform == "win32":
        return _read_windows()
    cmd = _read_cmd()
    if cmd is None:
        raise ClipboardError("no clipboard utility found (need pbpaste, wl-paste, xclip, or xsel)")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=3)
    except subprocess.TimeoutExpired as e:
        raise ClipboardError(f"clipboard read timed out ({cmd[0]})") from e
    if proc.returncode != 0:
        raise ClipboardError(f"clipboard read failed ({cmd[0]}): {proc.stderr.strip()}")
    return proc.stdout


def write_clipboard(text: str) -> None:
    """Write UTF-8 text to the system clipboard."""
    cmd = _write_cmd()
    if cmd is None:
        raise ClipboardError("no clipboard utility found (need pbcopy, wl-copy, xclip, or xsel)")
    try:
        proc = subprocess.run(cmd, input=text, capture_output=True, text=True, check=False, timeout=3)
    except subprocess.TimeoutExpired as e:
        raise ClipboardError(f"clipboard write timed out ({cmd[0]})") from e
    if proc.returncode != 0:
        raise ClipboardError(f"clipboard write failed ({cmd[0]}): {proc.stderr.strip()}")
