"""Read-only check for agents that run with permission prompts skipped (used by `doctor`).

It reports two things and never edits a file or prints a value:
  - Claude Code's `permissions.defaultMode` is `bypassPermissions` in `settings.json`;
  - a shell profile (`~/.bashrc`, `~/.zshrc`, ...) starts an agent with a skip flag.
The Shield `skip_permissions` setting (block by default, or warn) is reported as the mode in force.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import paths
from .vscode import strip_jsonc

SKIP_FLAG = re.compile(
    r"--(?:allow-)?dangerously-skip-permissions\b|--permission-mode[= ]bypassPermissions\b|--yolo\b"
)
PROFILE_NAMES = (".bashrc", ".bash_profile", ".profile", ".zshrc", ".zprofile")
MODES = ("block", "warn")


def shield_mode(shield_dir: Path | None = None) -> str:
    """The Shield `skip_permissions` setting in force. Defaults to `block` when unset or invalid."""
    path = (shield_dir or paths.shield_home()) / "config.json"
    try:
        data: Any = json.loads(strip_jsonc(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return "block"
    if isinstance(data, dict) and data.get("skip_permissions") in MODES:
        return str(data["skip_permissions"])
    return "block"


def _claude_findings(claude_dir: Path) -> list[str]:
    path = claude_dir / "settings.json"
    try:
        data: Any = json.loads(strip_jsonc(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        return []
    permissions = data.get("permissions") if isinstance(data, dict) else None
    if isinstance(permissions, dict) and permissions.get("defaultMode") == "bypassPermissions":
        return [f"Claude Code starts in bypassPermissions mode (permission prompts skipped): {path}"]
    return []


def _profile_findings(home: Path) -> list[str]:
    found: list[str] = []
    for name in PROFILE_NAMES:
        path = home / name
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if SKIP_FLAG.search(text):
            found.append(f"shell profile starts an agent with permission prompts skipped: {path}")
    return found


def report(*, home: Path | None = None, claude_dir: Path | None = None, shield_dir: Path | None = None) -> dict[str, Any]:
    """Return the mode in force and one warning per finding. Warnings never change the doctor exit code."""
    base_home = home or Path.home()
    warnings = [
        *_claude_findings(claude_dir or paths.claude_config_dir()),
        *_profile_findings(base_home),
    ]
    return {"skip_permissions": shield_mode(shield_dir), "warnings": warnings}
