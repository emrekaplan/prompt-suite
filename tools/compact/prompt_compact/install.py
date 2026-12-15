"""Safe atomic `init --apply` and `uninstall` for Claude Code and Copilot CLI hooks.

Safety guarantees:
- Never overwrite a settings file that cannot be parsed as a JSON object.
- Never remove or reorder existing user hooks.
- Write timestamped `.bak-YYYYMMDD-HHMMSS` backups before modifying existing files.
- Write atomically via temp file + os.replace.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

from . import config
from .launcher import classify_hook, exec_hook, migrate_hooks_map

CURRENT = "prompt-compact"  # legacy console-script name, still recognised so upgrades can rewrite it
MODULE = "prompt_compact"
_PY, _CL = exec_hook(MODULE, "claude")
_, _CP = exec_hook(MODULE, "copilot")

CLAUDE_HOOKS: dict[str, Any] = {
    "hooks": {
        "PreToolUse": [
            {
                "matcher": "Bash",
                "hooks": [
                    {
                        "type": "command",
                        "command": _PY,
                        "args": list(_CL),
                        "timeout": 5,
                    }
                ],
            }
        ],
        "UserPromptSubmit": [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": _PY,
                        "args": list(_CL),
                        "timeout": 30,
                    }
                ],
            }
        ],
    }
}

COPILOT_HOOKS: dict[str, Any] = {
    "version": 1,
    "hooks": {
        ev: [
            {
                "type": "command",
                "exec": _PY,
                "args": [*_CP, ev],
                "timeoutSec": 5,
            }
        ]
        for ev in ("preToolUse", "userPromptSubmitted")
    },
}


class ApplyError(Exception):
    """Raised when a settings file cannot be modified safely."""


def claude_settings_path() -> str:
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.join(base, "settings.json")


def copilot_hooks_path() -> str:
    base = os.environ.get("COPILOT_HOME") or os.path.expanduser("~/.copilot")
    return os.path.join(base, "hooks", "prompt_compact.json")


def _is_ours(hook: Any, client: str, *, current_only: bool = False) -> bool:
    kind = classify_hook(hook, client, CURRENT, MODULE)
    return kind == "current" if current_only else kind is not None


def _read_json(path: str) -> dict[str, Any] | None:
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise ApplyError(f"cannot read {path}: {e}") from None
    if not text.strip():
        return None
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ApplyError(f"{path} is not valid JSON ({e}); fix it or edit by hand") from None
    if not isinstance(data, dict):
        raise ApplyError(f"{path} does not hold a JSON object; edit by hand")
    return data


def _write_json(path: str, data: dict[str, Any]) -> str | None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    backup: str | None = None
    mode: int = 0o644
    if os.path.exists(path):
        mode = os.stat(path).st_mode & 0o777
        backup = f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copy2(path, backup)
    config.atomic_write_text(Path(path), json.dumps(data, indent=2) + "\n", mode=mode)
    return backup


def _claude_has_event(settings: dict[str, Any], event: str) -> bool:
    groups = settings.get("hooks", {}).get(event, [])
    if not isinstance(groups, list):
        return False
    for group in groups:
        if not isinstance(group, dict):
            continue
        for h in group.get("hooks", []):
            if _is_ours(h, "claude", current_only=True):
                return True
    return False


def claude_missing_events(path: str | None = None) -> list[str]:
    data = _read_json(path or claude_settings_path()) or {}
    return [ev for ev in CLAUDE_HOOKS["hooks"] if not _claude_has_event(data, ev)]


def copilot_missing_events(path: str | None = None) -> list[str]:
    data = _read_json(path or copilot_hooks_path()) or {}
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        return list(COPILOT_HOOKS["hooks"])
    missing = []
    for ev in COPILOT_HOOKS["hooks"]:
        entries = hooks.get(ev, [])
        if not isinstance(entries, list) or not any(_is_ours(h, "copilot", current_only=True) for h in entries):
            missing.append(ev)
    return missing


def _upgrade_claude_event(
    settings: dict[str, Any], event: str, desired_groups: list[dict[str, Any]]
) -> bool:
    desired_timeout = desired_groups[0]["hooks"][0]["timeout"]
    changed = False
    for group in settings["hooks"][event]:
        if not isinstance(group, dict):
            continue
        for h in group.get("hooks", []):
            if _is_ours(h, "claude") and (
                not isinstance(h.get("timeout"), int) or h["timeout"] < desired_timeout
            ):
                h["timeout"] = desired_timeout
                changed = True
    return changed


def apply_claude(path: str | None = None) -> tuple[bool, list[str], str | None]:
    """Merge Prompt Compact hooks into Claude Code settings.json."""
    target = path or claude_settings_path()
    data = _read_json(target)
    settings = copy.deepcopy(data) if data is not None else {}
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ApplyError(f"{target}: 'hooks' is not a JSON object")
    changed: list[str] = migrate_hooks_map(hooks, "claude", CURRENT, MODULE)
    for ev, desired_groups in CLAUDE_HOOKS["hooks"].items():
        if _claude_has_event(settings, ev):
            if _upgrade_claude_event(settings, ev, desired_groups) and ev not in changed:
                changed.append(ev)
            continue
        existing = hooks.setdefault(ev, [])
        if not isinstance(existing, list):
            raise ApplyError(f"{target}: hooks.{ev} is not a list")
        existing.extend(copy.deepcopy(desired_groups))
        if ev not in changed:
            changed.append(ev)
    if not changed:
        return False, [], None
    backup = _write_json(target, settings)
    return True, changed, backup


def apply_copilot(path: str | None = None) -> tuple[bool, list[str], str | None]:
    """Merge Prompt Compact hooks into Copilot CLI hooks/prompt_compact.json."""
    target = path or copilot_hooks_path()
    data = _read_json(target)
    doc = copy.deepcopy(data) if data is not None else {"version": 1, "hooks": {}}
    doc.setdefault("version", 1)
    hooks = doc.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ApplyError(f"{target}: 'hooks' is not a JSON object")
    added: list[str] = migrate_hooks_map(hooks, "copilot", CURRENT, MODULE)
    for ev, desired in COPILOT_HOOKS["hooks"].items():
        existing = hooks.setdefault(ev, [])
        if not isinstance(existing, list):
            raise ApplyError(f"{target}: hooks.{ev} is not a list")
        if any(_is_ours(h, "copilot") for h in existing):
            continue
        existing.extend(copy.deepcopy(desired))
        added.append(ev)
    if not added:
        return False, [], None
    backup = _write_json(target, doc)
    return True, added, backup


def remove_claude(path: str | None = None) -> tuple[bool, list[str], str | None]:
    """Remove only Prompt Compact hooks from Claude Code settings.json, preserving all others."""
    target = path or claude_settings_path()
    data = _read_json(target)
    if data is None:
        return False, [], None
    settings = copy.deepcopy(data)
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return False, [], None
    removed: list[str] = []
    for ev in list(hooks.keys()):
        groups = hooks[ev]
        if not isinstance(groups, list):
            continue
        new_groups = []
        ev_changed = False
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                new_groups.append(group)
                continue
            kept = [h for h in group["hooks"] if not _is_ours(h, "claude")]
            if len(kept) != len(group["hooks"]):
                ev_changed = True
            if kept:
                gcopy = dict(group)
                gcopy["hooks"] = kept
                new_groups.append(gcopy)
        if ev_changed:
            removed.append(ev)
            if new_groups:
                hooks[ev] = new_groups
            else:
                del hooks[ev]
    if not removed:
        return False, [], None
    if not hooks:
        del settings["hooks"]
    backup = _write_json(target, settings)
    return True, removed, backup


def remove_copilot(path: str | None = None) -> tuple[bool, list[str], str | None]:
    """Remove Prompt Compact hooks from Copilot CLI (deletes file if empty afterward)."""
    target = path or copilot_hooks_path()
    data = _read_json(target)
    if data is None:
        return False, [], None
    doc = copy.deepcopy(data)
    hooks = doc.get("hooks")
    if not isinstance(hooks, dict):
        return False, [], None
    removed: list[str] = []
    for ev in list(hooks.keys()):
        entries = hooks[ev]
        if not isinstance(entries, list):
            continue
        kept = [h for h in entries if not _is_ours(h, "copilot")]
        if len(kept) != len(entries):
            removed.append(ev)
            if kept:
                hooks[ev] = kept
            else:
                del hooks[ev]
    if not removed:
        return False, [], None
    if not hooks:
        os.unlink(target)
        return True, removed, None
    backup = _write_json(target, doc)
    return True, removed, backup
