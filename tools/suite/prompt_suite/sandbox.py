"""Heuristic check of the Copilot CLI sandbox prerequisites for hook interpreters.

Copilot CLI runs command hooks inside its sandbox. On Windows a startup failure shows up as
`CreateProcessSecurityEnvironment failed (HRESULT 0x80070002)` (file not found). The docs do not
document a per-hook allowlist, so this module only *reports* likely problems; it changes nothing.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import paths

# Variables whose directories "Allow dev tool access" makes readable (GitHub docs).
_DEV_TOOL_VARS = ("PATH", "PYTHONPATH", "GOPATH", "JAVA_HOME")


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(p))


def _is_within(child: str, parent: str) -> bool:
    c, p = _norm(child), _norm(parent)
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


def _env_dirs(env: Mapping[str, str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for var in _DEV_TOOL_VARS:
        for part in env.get(var, "").split(os.pathsep):
            part = part.strip().strip('"')
            if part:
                out.append((var, part))
    return out


def sandbox_enabled(settings_path: Path | None = None) -> bool | None:
    """`sandbox.enabled` from Copilot's settings.json, or None when unknown."""
    path = settings_path or paths.copilot_home_dir() / "settings.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    nested = data.get("sandbox")
    if isinstance(nested, dict) and isinstance(nested.get("enabled"), bool):
        return bool(nested["enabled"])
    dotted = data.get("sandbox.enabled")
    return dotted if isinstance(dotted, bool) else None


def sandbox_report(
    *,
    env: Mapping[str, str] | None = None,
    executable: str | None = None,
    settings_path: Path | None = None,
) -> dict[str, Any]:
    """Return {enabled, interpreter, interpreter_readable, missing_dirs, warnings}."""
    env = os.environ if env is None else env
    exe = executable or sys.executable
    exe_dir = os.path.dirname(exe)
    enabled = sandbox_enabled(settings_path)
    entries = _env_dirs(env)
    on_path = any(_is_within(exe_dir, d) for v, d in entries if v == "PATH")
    programs = env.get("LOCALAPPDATA", "")
    under_programs = bool(programs) and _is_within(exe_dir, os.path.join(programs, "Programs"))
    readable = on_path or under_programs
    missing = sorted({d for _, d in entries if not os.path.isdir(d)})

    warnings: list[str] = []
    if enabled is not False:
        if not readable:
            warnings.append(
                f"hook interpreter {exe} is not on PATH or under %LOCALAPPDATA%\\Programs, so Copilot's "
                "sandbox may not be able to start it; add its folder in /sandbox config (Filesystem, read-only) "
                "or reinstall with a system-wide Python"
            )
        if missing:
            shown = ", ".join(missing[:5]) + (" ..." if len(missing) > 5 else "")
            warnings.append(
                f"PATH/PYTHONPATH/GOPATH/JAVA_HOME lists directories that do not exist ({shown}); Copilot's "
                "sandbox grants access to these and may fail with 0x80070002. Remove them (unverified cause)"
            )
    return {
        "enabled": enabled,
        "interpreter": exe,
        "interpreter_readable": readable,
        "missing_dirs": missing,
        "warnings": warnings,
    }
