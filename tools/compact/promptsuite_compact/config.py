"""User-owned configuration, data paths, and per-repo overrides.

Configuration lives strictly inside the user's own data directory (never read from
untrusted repository dotfiles). Environment variables provide instant bypasses.
"""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from .envflag import env_state

PRESETS = ("safe", "balanced", "aggressive")
DEFAULT_MAX_LINES = 120
DEFAULT_GUARD_MAX_TOKENS = 2000


def default_config() -> dict[str, Any]:
    """Return a fresh default configuration dict (off by default after init)."""
    return {
        "enabled": False,
        "preset": "balanced",
        "max_lines": DEFAULT_MAX_LINES,
        "disabled_commands": [],
        "guard": {
            "enabled": False,
            "max_tokens": DEFAULT_GUARD_MAX_TOKENS,
            "copy": False,
            "preset": "balanced",
        },
        "ste": {
            "enabled": False,
            "model": "haiku",
            "effort": "low",
            "command": "claude",
            "timeout": 20,
            "min_chars": 60,
        },
        "repos": {},
    }


def data_dir() -> Path:
    """Return the platform-appropriate user data folder for promptsuite-compact."""
    override = os.environ.get("PROMPTSUITE_COMPACT_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "promptsuite-compact"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "promptsuite-compact"


def config_path() -> Path:
    return data_dir() / "config.json"


def db_path() -> Path:
    return data_dir() / "promptsuite-compact.db"


def raw_dir() -> Path:
    return data_dir() / "raw"


def errors_log_path() -> Path:
    return data_dir() / "errors.log"


def guard_state_path() -> Path:
    return data_dir() / "guard-last.json"


def guard_output_path() -> Path:
    return data_dir() / "guard-compacted.txt"


def _merge_defaults(raw: Any) -> dict[str, Any]:
    cfg = default_config()
    if not isinstance(raw, dict):
        return cfg
    if isinstance(raw.get("enabled"), bool):
        cfg["enabled"] = raw["enabled"]
    if raw.get("preset") in PRESETS:
        cfg["preset"] = raw["preset"]
    max_lines = raw.get("max_lines")
    if isinstance(max_lines, int) and not isinstance(max_lines, bool) and max_lines > 0:
        cfg["max_lines"] = max_lines
    disabled = raw.get("disabled_commands")
    if isinstance(disabled, list):
        cfg["disabled_commands"] = [
            str(x).strip().lower() for x in disabled if isinstance(x, str) and x.strip()
        ]
    guard = raw.get("guard")
    if isinstance(guard, dict):
        g = cfg["guard"]
        if isinstance(guard.get("enabled"), bool):
            g["enabled"] = guard["enabled"]
        mt = guard.get("max_tokens")
        if isinstance(mt, int) and not isinstance(mt, bool) and mt > 0:
            g["max_tokens"] = mt
        if isinstance(guard.get("copy"), bool):
            g["copy"] = guard["copy"]
        if guard.get("preset") in PRESETS:
            g["preset"] = guard["preset"]
    ste = raw.get("ste")
    if isinstance(ste, dict):
        t = cfg["ste"]
        if isinstance(ste.get("enabled"), bool):
            t["enabled"] = ste["enabled"]
        for key in ("model", "effort", "command"):
            if isinstance(ste.get(key), str) and ste[key].strip():
                t[key] = ste[key].strip()
        for key in ("timeout", "min_chars"):
            val = ste.get(key)
            if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                t[key] = val
    repos = raw.get("repos")
    if isinstance(repos, dict):
        clean_repos: dict[str, dict[str, Any]] = {}
        for name, entry in repos.items():
            if not isinstance(name, str) or not isinstance(entry, dict):
                continue
            item: dict[str, Any] = {}
            if isinstance(entry.get("enabled"), bool):
                item["enabled"] = entry["enabled"]
            if entry.get("preset") in PRESETS:
                item["preset"] = entry["preset"]
            rml = entry.get("max_lines")
            if isinstance(rml, int) and not isinstance(rml, bool) and rml > 0:
                item["max_lines"] = rml
            rdis = entry.get("disabled_commands")
            if isinstance(rdis, list):
                item["disabled_commands"] = [
                    str(x).strip().lower() for x in rdis if isinstance(x, str) and x.strip()
                ]
            if item:
                clean_repos[name] = item
        cfg["repos"] = clean_repos
    return cfg


def load_config() -> dict[str, Any]:
    """Load config.json, falling back safely to defaults on missing or invalid JSON."""
    path = config_path()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return default_config()
    try:
        parsed = json.loads(text)
    except ValueError:
        return default_config()
    return _merge_defaults(parsed)


def atomic_write_text(path: Path, content: str, *, mode: int | None = None) -> None:
    """Atomically write UTF-8 text to path via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".promptsuite_compact-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        if mode is not None and sys.platform != "win32":
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_config(cfg: dict[str, Any]) -> Path:
    """Atomically write normalized config.json into the user data directory."""
    normalized = _merge_defaults(cfg)
    path = config_path()
    atomic_write_text(path, json.dumps(normalized, indent=2) + "\n")
    return path


def detect_repo(cwd: str | None = None) -> str:
    """Identify the repo name by walking up for .git, or falling back to cwd basename."""
    start = Path(cwd or os.getcwd()).resolve()
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate.name
    return start.name or "unknown"


def env_bypass() -> bool:
    """Return True when PROMPTSUITE_COMPACT explicitly disables compaction."""
    return env_state("PROMPTSUITE_COMPACT") is False


def env_guard_bypass() -> bool:
    """Return True when PROMPTSUITE_COMPACT or PROMPTSUITE_COMPACT_GUARD disables the guardrail."""
    if env_bypass():
        return True
    return env_state("PROMPTSUITE_COMPACT_GUARD") is False


def env_ste_bypass() -> bool:
    """Return True when PROMPTSUITE_COMPACT or PROMPTSUITE_COMPACT_STE disables STE."""
    if env_bypass():
        return True
    return env_state("PROMPTSUITE_COMPACT_STE") is False


def ensure_data_dir() -> Path:
    """Create the user data directory with owner-only permissions (0700 on POSIX)."""
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        os.chmod(folder, 0o700)
    return folder


def unsafe_purge_reason(target: Path) -> str | None:
    """Return a reason string if `target` is unsafe to recursively delete, else None."""
    if target.is_symlink():
        return f"refusing to purge symlink path: {target}"
    resolved = target.resolve()
    if resolved == resolved.parent:
        return f"refusing to purge filesystem root: {resolved}"
    home = Path.home().resolve()
    if resolved == home or home.is_relative_to(resolved):
        return f"refusing to purge home directory or ancestor: {resolved}"
    if resolved == Path(tempfile.gettempdir()).resolve():
        return f"refusing to purge system temp directory: {resolved}"
    return None


def effective_config(cfg: dict[str, Any], repo: str | None = None) -> dict[str, Any]:
    """Resolve effective config for a given repo (applying user-owned repo overrides)."""
    eff = copy.deepcopy(cfg)
    if repo and isinstance(cfg.get("repos"), dict) and repo in cfg["repos"]:
        ov = cfg["repos"][repo]
        for key in ("enabled", "preset", "max_lines"):
            if key in ov:
                eff[key] = ov[key]
        if "disabled_commands" in ov:
            merged = list(eff.get("disabled_commands", []))
            for item in ov["disabled_commands"]:
                if item not in merged:
                    merged.append(item)
            eff["disabled_commands"] = merged
    env_enabled = env_state("PROMPTSUITE_COMPACT")
    if env_enabled is not None:
        eff["enabled"] = env_enabled
    return eff
