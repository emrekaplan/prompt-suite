"""`init --apply`: merge the hook config into the user's Claude Code and Copilot CLI settings.

Safety rules: never write a file we could not parse, never remove or reorder existing entries,
back up a file before changing it, and write atomically so a crash cannot leave half a file.
"""
import copy
import json
import os
import shutil
import tempfile
import time

from .cli import CLAUDE_HOOKS, COPILOT_HOOKS


class ApplyError(Exception):
    """A settings file could not be changed safely; nothing was written."""


def claude_settings_path() -> str:
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.join(base, "settings.json")


def copilot_hooks_path() -> str:
    base = os.environ.get("COPILOT_HOME") or os.path.expanduser("~/.copilot")
    return os.path.join(base, "hooks", "prompt_telemetry.json")


def _is_ours(hook, client: str) -> bool:
    if not isinstance(hook, dict):
        return False
    args = hook.get("args")
    exe = hook.get("command") if client == "claude" else hook.get("exec")
    if exe in ("prompt-telemetry", "prompt_telemetry") and isinstance(args, list) and args[:2] == ["hook", client]:
        return True
    # Shell-form entries written by hand, e.g. "prompt_telemetry hook claude".
    shell = [hook.get(k) for k in ("command", "bash", "powershell")]
    return any(isinstance(s, str) and (f"prompt-telemetry hook {client}" in s or f"prompt_telemetry hook {client}" in s)
               for s in shell)


def _read_json(path: str) -> dict | None:
    """Parsed JSON object, None if the file is missing or empty; ApplyError if it is not a JSON object."""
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
        raise ApplyError(f"{path} is not valid JSON ({e}); fix it or add the snippet by hand") from None
    if not isinstance(data, dict):
        raise ApplyError(f"{path} does not hold a JSON object; add the snippet by hand")
    return data


def _write_json(path: str, data: dict) -> str | None:
    """Atomically replace path, keeping its mode; returns the backup path if a file was replaced."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    backup = None
    mode = None
    if os.path.exists(path):
        mode = os.stat(path).st_mode & 0o777
        backup = f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copy2(path, backup)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".prompt_telemetry-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.chmod(tmp, mode if mode is not None else 0o644)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return backup


def claude_missing_events(settings: dict | None) -> list[str]:
    """Hook events from CLAUDE_HOOKS that have no prompt_telemetry entry in settings."""
    hooks = (settings or {}).get("hooks")
    hooks = hooks if isinstance(hooks, dict) else {}
    missing = []
    for event in CLAUDE_HOOKS["hooks"]:
        groups = hooks.get(event)
        groups = groups if isinstance(groups, list) else []
        entries = [h for g in groups if isinstance(g, dict) and isinstance(g.get("hooks"), list)
                   for h in g["hooks"]]
        if not any(_is_ours(h, "claude") for h in entries):
            missing.append(event)
    return missing


def copilot_missing_events(config: dict | None) -> list[str]:
    hooks = (config or {}).get("hooks")
    hooks = hooks if isinstance(hooks, dict) else {}
    missing = []
    for event in COPILOT_HOOKS["hooks"]:
        entries = hooks.get(event)
        entries = entries if isinstance(entries, list) else []
        if not any(_is_ours(h, "copilot") for h in entries):
            missing.append(event)
    return missing


def apply_claude(path: str | None = None) -> tuple[str, list[str], str | None]:
    """Add missing prompt_telemetry hooks to Claude Code settings. Returns (path, added events, backup)."""
    path = path or claude_settings_path()
    settings = _read_json(path) or {}
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ApplyError(f'"hooks" in {path} is not an object; add the snippet by hand')
    added = claude_missing_events(settings)
    for event in added:
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise ApplyError(f'"hooks.{event}" in {path} is not a list; add the snippet by hand')
        groups.extend(copy.deepcopy(CLAUDE_HOOKS["hooks"][event]))
    backup = _write_json(path, settings) if added else None
    return path, added, backup


def apply_copilot(path: str | None = None) -> tuple[str, list[str], str | None]:
    """Write the Copilot CLI hooks file (prompt_telemetry owns it). Returns (path, events written, backup)."""
    path = path or copilot_hooks_path()
    current = _read_json(path)
    if current == COPILOT_HOOKS:
        return path, [], None
    backup = _write_json(path, copy.deepcopy(COPILOT_HOOKS))
    return path, list(COPILOT_HOOKS["hooks"]), backup
