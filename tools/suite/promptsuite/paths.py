"""Platform paths, atomic writes, and local source detection for PromptSuite."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

_REPO_TOOLS = ("telemetry", "compact", "library")


def _platform_data_dir(app_name: str, env_var: str) -> Path:
    override = os.environ.get(env_var)
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / app_name
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / app_name


def suite_home() -> Path:
    return _platform_data_dir("promptsuite", "PROMPTSUITE_HOME")


def legacy_router_stage_dir() -> Path:
    """Staging dir written by PromptSuite releases before the router was removed (cleanup only)."""
    return suite_home() / "router"


def cache_dir() -> Path:
    return suite_home() / "cache"


def telemetry_home() -> Path:
    return _platform_data_dir("promptsuite-telemetry", "PROMPTSUITE_TELEMETRY_HOME")


def compact_home() -> Path:
    return _platform_data_dir("promptsuite-compact", "PROMPTSUITE_COMPACT_HOME")


def library_home() -> Path:
    return _platform_data_dir("promptsuite-library", "PROMPTSUITE_LIBRARY_HOME")


def shield_home() -> Path:
    return _platform_data_dir("promptsuite-shield", "PROMPTSUITE_SHIELD_HOME")


def estimate_home() -> Path:
    return _platform_data_dir("promptsuite-estimate", "PROMPTSUITE_ESTIMATE_HOME")


def flightlog_home() -> Path:
    return _platform_data_dir("promptsuite-flightlog", "PROMPTSUITE_FLIGHTLOG_HOME")


def claude_config_dir() -> Path:
    override = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(override).expanduser() if override else Path.home() / ".claude"


def copilot_home_dir() -> Path:
    override = os.environ.get("COPILOT_HOME")
    return Path(override).expanduser() if override else Path.home() / ".copilot"


def atomic_write_text(path: Path, content: str, *, mode: int | None = 0o600) -> None:
    """Atomically write UTF-8 text via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".promptsuite-", suffix=".tmp")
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


def is_bundle_dir(path: Path) -> bool:
    """Return True if `path` looks like an extracted PromptSuite release bundle."""
    if not path.is_dir():
        return False
    patterns = (
        "promptsuite_telemetry-*.whl",
        "promptsuite_compact-*.whl",
        "promptsuite_library-*.whl",
        "promptsuite_shield-*.whl",
        "promptsuite_estimate-*.whl",
        "promptsuite_flightlog-*.whl",
        "promptsuite-*.whl",
    )
    return any(any(path.glob(pat)) for pat in patterns)


def is_repo_dir(path: Path) -> bool:
    """Return True if `path` looks like a PromptSuite repository checkout."""
    if not (path / "VERSION").is_file():
        return False
    return all((path / "tools" / t).is_dir() for t in _REPO_TOOLS)


def detect_local_source(cwd: str | Path | None = None) -> tuple[str, Path] | None:
    """Auto-detect an extracted release bundle or repo checkout from `cwd`."""
    start = Path(cwd or os.getcwd()).resolve()
    for candidate in (start, start.parent):
        if is_bundle_dir(candidate):
            return ("bundle", candidate)
    for candidate in (start, *start.parents):
        if is_repo_dir(candidate):
            return ("repo", candidate)
    return None
