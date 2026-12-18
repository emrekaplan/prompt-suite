"""User-owned configuration, data paths, and per-repo overrides for PromptSuite Shield.

Configuration lives strictly inside the user's own data directory (never auto-read
from untrusted repository dotfiles). Environment variables provide instant bypasses.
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

PRESETS = ("safe", "balanced", "strict")
TOOL_ACTIONS = ("ask", "deny")
SKIP_PERMISSIONS_MODES = ("block", "warn")
SURFACES = ("prompts", "tools")
CATEGORIES = ("secret", "pii_strict", "pii_extended", "entropy", "command", "path")
SEVERITIES = ("high", "medium")
ALLOWLIST_KINDS = ("fingerprints", "rules", "paths", "patterns")
DEFAULT_RETRY_WINDOW_SEC = 60



def default_config() -> dict[str, Any]:
    """Return a fresh default configuration dict (off by default after init)."""
    return {
        "enabled": False,
        "preset": "balanced",
        "surfaces": {"prompts": True, "tools": True},
        "tool_action": "ask",
        "skip_permissions": "block",
        "fail_closed": False,
        "copy_redacted": False,
        "retry_window_sec": DEFAULT_RETRY_WINDOW_SEC,
        "categories": {},
        "disabled_rules": [],
        "rule_actions": {},
        "custom_rules": [],
        "allowlist": {
            "fingerprints": [],
            "rules": [],
            "paths": [],
            "patterns": [],
        },
        "repos": {},
    }


def data_dir() -> Path:
    """Return the platform-appropriate user data folder for promptsuite-shield."""
    override = os.environ.get("PROMPTSUITE_SHIELD_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "promptsuite-shield"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "promptsuite-shield"


def ensure_data_dir() -> Path:
    """Create the user data directory with owner-only permissions (0700 on POSIX)."""
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        os.chmod(folder, 0o700)
    return folder


def config_path() -> Path:
    return data_dir() / "config.json"


def events_path() -> Path:
    return data_dir() / "events.jsonl"


def salt_path() -> Path:
    return data_dir() / "hash_salt"


def errors_log_path() -> Path:
    return data_dir() / "errors.log"


def last_redacted_path() -> Path:
    return data_dir() / "last-redacted.txt"


def retry_state_path() -> Path:
    return data_dir() / "retry-state.json"


def _clean_str_list(raw: Any, *, lower: bool = False) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        val = item.strip()
        if lower:
            val = val.lower()
        if val and val not in out:
            out.append(val)
    return out


def _clean_allowlist(raw: Any) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {k: [] for k in ALLOWLIST_KINDS}
    if not isinstance(raw, dict):
        return out
    for kind in ALLOWLIST_KINDS:
        out[kind] = _clean_str_list(raw.get(kind), lower=(kind in {"fingerprints", "rules"}))
    return out


def _clean_rule_actions(raw: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    if not isinstance(raw, dict):
        return out
    for rule_id, action in raw.items():
        if isinstance(rule_id, str) and rule_id.strip() and action in TOOL_ACTIONS:
            out[rule_id.strip().lower()] = action
    return out


def _clean_custom_rules(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        rid = str(entry.get("id") or "").strip().lower()
        cat = str(entry.get("category") or "secret").strip().lower()
        sev = str(entry.get("severity") or "high").strip().lower()
        pat = entry.get("pattern")
        label = str(entry.get("label") or rid.upper()).strip().upper()
        desc = str(entry.get("description") or f"Custom rule {rid}").strip()
        if not rid or rid in seen or cat not in CATEGORIES or sev not in SEVERITIES:
            continue
        if not isinstance(pat, str) or not pat:
            continue
        seen.add(rid)
        out.append(
            {
                "id": rid,
                "category": cat,
                "severity": sev,
                "pattern": pat,
                "label": label,
                "description": desc,
            }
        )
    return out


def _clean_surfaces(raw: Any, defaults: dict[str, bool]) -> dict[str, bool]:
    out = dict(defaults)
    if not isinstance(raw, dict):
        return out
    for key in SURFACES:
        if isinstance(raw.get(key), bool):
            out[key] = raw[key]
    return out


def _clean_categories(raw: Any) -> dict[str, bool]:
    out: dict[str, bool] = {}
    if not isinstance(raw, dict):
        return out
    for cat, val in raw.items():
        if cat in CATEGORIES and isinstance(val, bool):
            out[cat] = val
    return out


def _merge_defaults(raw: Any) -> dict[str, Any]:
    cfg = default_config()
    if not isinstance(raw, dict):
        return cfg
    if isinstance(raw.get("enabled"), bool):
        cfg["enabled"] = raw["enabled"]
    if raw.get("preset") in PRESETS:
        cfg["preset"] = raw["preset"]
    cfg["surfaces"] = _clean_surfaces(raw.get("surfaces"), cfg["surfaces"])
    if raw.get("tool_action") in TOOL_ACTIONS:
        cfg["tool_action"] = raw["tool_action"]
    if raw.get("skip_permissions") in SKIP_PERMISSIONS_MODES:
        cfg["skip_permissions"] = raw["skip_permissions"]
    if isinstance(raw.get("fail_closed"), bool):
        cfg["fail_closed"] = raw["fail_closed"]
    if isinstance(raw.get("copy_redacted"), bool):
        cfg["copy_redacted"] = raw["copy_redacted"]
    rwin = raw.get("retry_window_sec")
    if isinstance(rwin, int) and not isinstance(rwin, bool) and rwin > 0:
        cfg["retry_window_sec"] = rwin
    cfg["categories"] = _clean_categories(raw.get("categories"))
    cfg["disabled_rules"] = _clean_str_list(raw.get("disabled_rules"), lower=True)
    cfg["rule_actions"] = _clean_rule_actions(raw.get("rule_actions"))
    cfg["custom_rules"] = _clean_custom_rules(raw.get("custom_rules"))
    cfg["allowlist"] = _clean_allowlist(raw.get("allowlist"))

    repos = raw.get("repos")
    if isinstance(repos, dict):
        clean_repos: dict[str, dict[str, Any]] = {}
        for name, entry in repos.items():
            if not isinstance(name, str) or not name.strip() or not isinstance(entry, dict):
                continue
            item: dict[str, Any] = {}
            if isinstance(entry.get("enabled"), bool):
                item["enabled"] = entry["enabled"]
            if entry.get("preset") in PRESETS:
                item["preset"] = entry["preset"]
            if entry.get("tool_action") in TOOL_ACTIONS:
                item["tool_action"] = entry["tool_action"]
            if isinstance(entry.get("surfaces"), dict):
                surf = {k: entry["surfaces"][k] for k in SURFACES if isinstance(entry["surfaces"].get(k), bool)}
                if surf:
                    item["surfaces"] = surf
            dis = _clean_str_list(entry.get("disabled_rules"), lower=True)
            if dis:
                item["disabled_rules"] = dis
            ra = _clean_rule_actions(entry.get("rule_actions"))
            if ra:
                item["rule_actions"] = ra
            al = _clean_allowlist(entry.get("allowlist"))
            if any(al.values()):
                item["allowlist"] = al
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


def atomic_write_text(path: Path, content: str, *, mode: int | None = 0o600) -> None:
    """Atomically write UTF-8 text to path via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent == data_dir() and sys.platform != "win32":
        os.chmod(path.parent, 0o700)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".promptsuite_shield-", suffix=".tmp")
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
    """Atomically write normalized config.json (0600) into the user data directory."""
    ensure_data_dir()
    normalized = _merge_defaults(cfg)
    path = config_path()
    atomic_write_text(path, json.dumps(normalized, indent=2) + "\n", mode=0o600)
    return path


def detect_repo(cwd: str | None = None) -> str:
    """Identify the repo name by walking up for .git, or falling back to cwd basename."""
    start = Path(cwd or os.getcwd()).resolve()
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate.name
    return start.name or "unknown"


def env_bypass() -> bool:
    """Return True when PROMPTSUITE_SHIELD explicitly disables shielding."""
    return env_state("PROMPTSUITE_SHIELD") is False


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
    """Resolve effective config for a repo, merging user-owned repo overrides and env vars."""
    eff = copy.deepcopy(cfg)
    repos = cfg.get("repos")
    if repo and isinstance(repos, dict) and repo in repos:
        ov = repos[repo]
        for key in ("enabled", "preset", "tool_action"):
            if key in ov:
                eff[key] = ov[key]
        if isinstance(ov.get("surfaces"), dict):
            eff["surfaces"].update(ov["surfaces"])
        for rule_id in ov.get("disabled_rules", []):
            if rule_id not in eff["disabled_rules"]:
                eff["disabled_rules"].append(rule_id)
        if isinstance(ov.get("rule_actions"), dict):
            eff["rule_actions"].update(ov["rule_actions"])
        if isinstance(ov.get("allowlist"), dict):
            for kind in ALLOWLIST_KINDS:
                for item in ov["allowlist"].get(kind, []):
                    if item not in eff["allowlist"][kind]:
                        eff["allowlist"][kind].append(item)

    env_enabled = env_state("PROMPTSUITE_SHIELD")
    if env_enabled is not None:
        eff["enabled"] = env_enabled
    return eff
