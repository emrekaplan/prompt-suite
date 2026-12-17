"""User-owned configuration, data paths, presets, and per-repo overrides.

Configuration lives strictly in the user's own data directory; repository dotfiles
are never auto-loaded. `PROMPTSUITE_ESTIMATE=0` bypasses every hook instantly.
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

# fill: projected % of the context window; turn: mid turn total; fresh: fresh input tokens.
PRESETS: dict[str, dict[str, int]] = {
    "relaxed": {"fill": 85, "turn": 100_000, "fresh": 30_000},
    "balanced": {"fill": 70, "turn": 50_000, "fresh": 15_000},
    "strict": {"fill": 55, "turn": 25_000, "fresh": 8_000},
}
ADVISORIES = ("warn", "always", "off")
DEFAULT_WINDOW = 200_000
OVERRIDE_KEYS = ("warn_pct", "warn_turn", "warn_input")



def default_config() -> dict[str, Any]:
    """Return a fresh default configuration (hooks are OFF until `on`)."""
    return {
        "enabled": False,
        "preset": "balanced",
        "advisory": "warn",
        "context_window": DEFAULT_WINDOW,
        "warn_pct": None,
        "warn_turn": None,
        "warn_input": None,
        "repos": {},
    }


def data_dir() -> Path:
    """Return the platform-appropriate user data folder for promptsuite-estimate."""
    override = os.environ.get("PROMPTSUITE_ESTIMATE_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "promptsuite-estimate"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "promptsuite-estimate"


def ensure_data_dir() -> Path:
    """Create the data directory with owner-only permissions (0700 on POSIX)."""
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        os.chmod(folder, 0o700)
    return folder


def config_path() -> Path:
    return data_dir() / "config.json"


def db_path() -> Path:
    return data_dir() / "promptsuite-estimate.db"


def salt_path() -> Path:
    return data_dir() / "hash_salt"


def errors_log_path() -> Path:
    return data_dir() / "errors.log"


def _pos_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _clean_overrides(raw: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if raw.get("preset") in PRESETS:
        out["preset"] = raw["preset"]
    if raw.get("advisory") in ADVISORIES:
        out["advisory"] = raw["advisory"]
    for key in ("context_window", *OVERRIDE_KEYS):
        val = _pos_int(raw.get(key))
        if val is not None:
            out[key] = val
    return out


def normalize(raw: Any) -> dict[str, Any]:
    """Merge arbitrary JSON onto defaults, dropping anything invalid."""
    cfg = default_config()
    if not isinstance(raw, dict):
        return cfg
    if isinstance(raw.get("enabled"), bool):
        cfg["enabled"] = raw["enabled"]
    cfg.update(_clean_overrides(raw))
    repos = raw.get("repos")
    if isinstance(repos, dict):
        for name, entry in repos.items():
            if isinstance(name, str) and name.strip() and isinstance(entry, dict):
                clean = _clean_overrides(entry)
                if isinstance(entry.get("enabled"), bool):
                    clean["enabled"] = entry["enabled"]
                if clean:
                    cfg["repos"][name] = clean
    return cfg


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Load config.json (or an explicit `--config` file), defaulting safely."""
    target = Path(path) if path else config_path()
    try:
        parsed = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default_config()
    return normalize(parsed)


def atomic_write_text(path: Path, content: str, *, mode: int | None = 0o600) -> None:
    """Atomically write UTF-8 text via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".promptsuite_estimate-", suffix=".tmp")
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
    """Atomically write normalized config.json (0600)."""
    ensure_data_dir()
    path = config_path()
    atomic_write_text(path, json.dumps(normalize(cfg), indent=2) + "\n", mode=0o600)
    return path


def detect_repo(cwd: str | None = None) -> str:
    """Identify the repo name by walking up for .git, else the cwd basename."""
    start = Path(cwd or os.getcwd()).resolve()
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate.name
    return start.name or "unknown"


def env_flag() -> bool | None:
    """Return False when PROMPTSUITE_ESTIMATE disables, True when it forces on, else None."""
    return env_state("PROMPTSUITE_ESTIMATE")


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
    """Resolve config for a repo plus env, adding resolved `thresholds`."""
    eff = copy.deepcopy(cfg)
    ov = cfg.get("repos", {}).get(repo or "")
    if ov:
        eff.update(ov)
    flag = env_flag()
    if flag is not None:
        eff["enabled"] = flag
    base = PRESETS[eff["preset"]]
    eff["thresholds"] = {
        "fill": eff["warn_pct"] or base["fill"],
        "turn": eff["warn_turn"] or base["turn"],
        "fresh": eff["warn_input"] or base["fresh"],
    }
    return eff
