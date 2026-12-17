"""Read-only check of how VS Code can pick up PromptSuite (used by `doctor`).

VS Code reads Copilot hooks from `~/.copilot/hooks/` (see the Copilot hooks docs, preview) and
the Claude Code extension reads `~/.claude/settings.json`, which the CLI also uses. This module
only reports what it finds and prints the snippets to add by hand. It never writes: VS Code's
`settings.json` allows comments, so a safe rewrite is not possible.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from . import paths
from .launcher import localize

OTEL_KEY = "github.copilot.chat.otel.outfile"
WATCHED_KEYS = ("chat.useHooks", "chat.hooks.showWarnings", OTEL_KEY)
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")


def user_settings_path(
    platform: str | None = None, env: Mapping[str, str] | None = None, home: str | Path | None = None
) -> Path:
    """VS Code's user settings.json for this platform (Windows: %APPDATA%, macOS, Linux: XDG)."""
    plat = sys.platform if platform is None else platform
    environ = os.environ if env is None else env
    home_dir = Path(home) if home is not None else Path.home()
    if plat == "win32":
        base = Path(environ.get("APPDATA") or (home_dir / "AppData" / "Roaming"))
    elif plat == "darwin":
        base = home_dir / "Library" / "Application Support"
    else:
        base = Path(environ.get("XDG_CONFIG_HOME") or (home_dir / ".config"))
    return base / "Code" / "User" / "settings.json"


def strip_jsonc(text: str) -> str:
    """Remove `//` and `/* */` comments and trailing commas, keeping string contents intact."""
    out: list[str] = []
    i, n, in_str = 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
        elif c == '"':
            in_str = True
            out.append(c)
            i += 1
        elif text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end < 0 else end
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
        else:
            out.append(c)
            i += 1
    return _TRAILING_COMMA.sub(r"\1", "".join(out))


def _read_settings(path: Path) -> tuple[str, dict[str, Any], str | None]:
    """Return (status, values, error). status is missing, unreadable, invalid or ok."""
    if not path.exists():
        return "missing", {}, None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return "unreadable", {}, str(exc)
    try:
        data = json.loads(strip_jsonc(text))
    except ValueError as exc:
        return "invalid", {}, str(exc)
    if not isinstance(data, dict):
        return "invalid", {}, "top level is not a JSON object"
    return "ok", data, None


def _text_mentions_promptsuite(path: Path) -> bool:
    try:
        return "promptsuite" in path.read_text(encoding="utf-8").lower()
    except OSError:
        return False


def report(
    *,
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
    home: str | Path | None = None,
    copilot_home: str | Path | None = None,
    claude_dir: str | Path | None = None,
    telemetry_installed: bool = False,
    which: Callable[[str], str | None] = shutil.which,
) -> dict[str, Any]:
    """Return what VS Code needs for PromptSuite, plus hints. Read-only; never changes a file."""
    settings = user_settings_path(platform, env, home)
    cop = Path(copilot_home) if copilot_home is not None else paths.copilot_home_dir()
    cla = Path(claude_dir) if claude_dir is not None else paths.claude_config_dir()
    status, values, error = _read_settings(settings)
    keys = {k: values.get(k) for k in WATCHED_KEYS}
    hook_files = sorted(p.name for p in (cop / "hooks").glob("promptsuite_*.json")) if (cop / "hooks").is_dir() else []
    otel_path = str(paths.telemetry_home() / "otel" / "vscode.jsonl")

    hints: list[str] = []
    if telemetry_installed and keys[OTEL_KEY] is None:
        hints.append(f'add to VS Code settings.json for Copilot token counts: "{OTEL_KEY}": "{otel_path}"')
    if not hook_files:
        hints.append(localize("python -m promptsuite init --apply --copilot") + "  (Copilot hooks for VS Code)")
    warnings: list[str] = []
    if status in ("invalid", "unreadable"):
        warnings.append(f"VS Code settings.json could not be read ({error}); PromptSuite does not edit it, fix it by hand")

    return {
        "settings_path": str(settings),
        "settings": status,
        "error": error,
        "keys": keys,
        "copilot_hook_files": hook_files,
        "claude_hooks_shared": _text_mentions_promptsuite(cla / "settings.json"),
        "code_cli": which("code") is not None,
        "hints": hints,
        "warnings": warnings,
    }
