"""Paths, user configuration, and atomic file helpers for PromptSuite Library."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_PREFIX = "pl-"
PROJECT_DIR_NAME = ".promptsuite-library"
PREFIX_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,15}$")


def default_config() -> dict[str, Any]:
    return {
        "prefix": DEFAULT_PREFIX,
        "include_builtins": True,
        "default_max_tokens": None,
    }


def data_dir() -> Path:
    """Return the platform-appropriate user data directory for promptsuite-library."""
    override = os.environ.get("PROMPTSUITE_LIBRARY_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "promptsuite-library"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "promptsuite-library"


def user_templates_dir() -> Path:
    return data_dir() / "templates"


def config_path() -> Path:
    return data_dir() / "config.json"


def manifest_path() -> Path:
    return data_dir() / "sync-manifest.json"


def find_project_dir(cwd: str | None = None) -> Path | None:
    """Find the nearest `.promptsuite-library/` directory walking up from cwd (stopping at git root)."""
    start = Path(cwd or os.getcwd()).resolve()
    for candidate in (start, *start.parents):
        probe = candidate / PROJECT_DIR_NAME
        if probe.is_dir():
            return probe
        if (candidate / ".git").exists():
            return None
    return None


def project_root(cwd: str | None = None) -> Path:
    """Return the enclosing git root if present, otherwise cwd."""
    start = Path(cwd or os.getcwd()).resolve()
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return start


def claude_skills_dir(target: str = "user", cwd: str | None = None) -> Path:
    if target == "project":
        return project_root(cwd) / ".claude" / "skills"
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return Path(base) / "skills"


def copilot_prompts_dir(target: str = "user", cwd: str | None = None) -> Path:
    if target == "project":
        return project_root(cwd) / ".github" / "prompts"
    base = os.environ.get("COPILOT_HOME") or os.path.expanduser("~/.copilot")
    return Path(base) / "prompts"


def atomic_write_text(path: Path, content: str, *, mode: int | None = None) -> None:
    """Atomically write UTF-8 text via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".promptsuite_library-", suffix=".tmp")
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


def validate_prefix(value: str) -> str:
    """Validate a command prefix against path traversal or unsafe filenames."""
    cleaned = value.strip()
    if not PREFIX_RE.fullmatch(cleaned):
        raise ValueError(f"invalid prefix {value!r}; must match ^[a-z0-9][a-z0-9_-]{{0,15}}$")
    return cleaned


def _normalize_config(raw: Any) -> dict[str, Any]:
    cfg = default_config()
    if not isinstance(raw, dict):
        return cfg
    raw_prefix = raw.get("prefix")
    if isinstance(raw_prefix, str) and PREFIX_RE.fullmatch(raw_prefix.strip()):
        cfg["prefix"] = raw_prefix.strip()
    if isinstance(raw.get("include_builtins"), bool):
        cfg["include_builtins"] = raw["include_builtins"]
    mt = raw.get("default_max_tokens")
    if isinstance(mt, int) and not isinstance(mt, bool) and mt > 0:
        cfg["default_max_tokens"] = mt
    return cfg


def load_config() -> dict[str, Any]:
    path = config_path()
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default_config()
    return _normalize_config(parsed)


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


def save_config(cfg: dict[str, Any]) -> Path:
    normalized = _normalize_config(cfg)
    path = config_path()
    atomic_write_text(path, json.dumps(normalized, indent=2) + "\n")
    return path
