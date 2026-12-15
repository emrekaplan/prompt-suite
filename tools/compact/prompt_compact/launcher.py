# Vendored from tools/_shared/launcher.py. Edit that file, then run `python tools/_shared/sync.py`.
"""Build and recognise hook commands that run a tool as `<python> -m <module>`.

No console-script .exe is involved: managed Windows clients and the Copilot CLI sandbox
block or cannot resolve those launchers. The interpreter is an absolute path so the
command does not depend on PATH inside a sandbox.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from typing import Any


def python_exe() -> str:
    """Absolute path of the running interpreter (falls back to a bare name if unknown)."""
    exe = sys.executable
    return os.path.abspath(exe) if exe else ("python" if os.name == "nt" else "python3")


def module_argv(module: str, *rest: str) -> list[str]:
    """Argv that runs `python -m <module> <rest...>` with an absolute interpreter."""
    return [python_exe(), "-m", module, *rest]


def shell_join(argv: list[str]) -> str:
    """Quote argv for one command string (Windows rules on nt, POSIX rules elsewhere)."""
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def exec_hook(module: str, client: str, *rest: str) -> tuple[str, list[str]]:
    """(executable, args) for a hook entry: python, ['-m', module, 'hook', client, ...]."""
    return python_exe(), ["-m", module, "hook", client, *rest]


def _is_python(exe: Any) -> bool:
    if not isinstance(exe, str):
        return False
    base = os.path.basename(exe.replace("\\", "/")).lower()
    return base.startswith("python") or base in ("py", "py.exe", "pythonw.exe")


def classify_hook(hook: Any, client: str, name: str, module: str, extra_names: tuple[str, ...] = ()) -> str | None:
    """Return 'current' (python -m form), 'legacy' (console script name) or None (not ours).

    Shell-form strings are classified too (`prompt-x hook claude` is legacy).
    """
    if not isinstance(hook, dict):
        return None
    args = hook.get("args")
    exe = hook.get("command") if client == "claude" else hook.get("exec")
    if isinstance(args, list):
        if exe in (name, *extra_names) and args[:2] == ["hook", client]:
            return "legacy"
        if _is_python(exe) and args[:4] == ["-m", module, "hook", client]:
            return "current"
    for key in ("command", "bash", "powershell"):
        val = hook.get(key)
        if isinstance(val, str):
            if f"-m {module} hook {client}" in val:
                return "current"
            if _legacy_shell_re((name, *extra_names), client).search(val):
                return "legacy"
    return None


def retarget(hook: dict[str, Any], client: str, desired_exe: str, desired_args: list[str]) -> bool:
    """Point an exec-form hook at the desired interpreter and args, keeping other fields."""
    key = "command" if client == "claude" else "exec"
    if hook.get(key) == desired_exe and hook.get("args") == desired_args:
        return False
    hook[key] = desired_exe
    hook["args"] = list(desired_args)
    return True


def _legacy_shell_re(names: tuple[str, ...], client: str) -> re.Pattern[str]:
    alt = "|".join(re.escape(n) for n in names)
    return re.compile(rf"(?:\S*[\\/])?(?:{alt})(?:\.exe)?(?=\s+hook\s+{client}\b)")


def rewrite_shell(val: str, client: str, names: tuple[str, ...], module: str) -> str:
    """Replace `[path/]prompt-x[.exe] hook <client>` in a shell string with `python -m module hook <client>`."""
    return _legacy_shell_re(names, client).sub(lambda _m: shell_join(module_argv(module)), val)


def migrate_hooks_map(hooks: Any, client: str, name: str, module: str, extra_names: tuple[str, ...] = ()) -> list[str]:
    """Rewrite console-script hook entries in `hooks` (event -> groups/entries) to `python -m`.

    Returns the events changed. Other entries and fields are left alone.
    """
    changed: list[str] = []
    if not isinstance(hooks, dict):
        return changed
    exe, base = exec_hook(module, client)
    for event, items in hooks.items():
        if not isinstance(items, list):
            continue
        flat: list[Any] = []
        for item in items:
            if client == "claude" and isinstance(item, dict) and isinstance(item.get("hooks"), list):
                flat.extend(item["hooks"])
            else:
                flat.append(item)
        hit = False
        for h in flat:
            if classify_hook(h, client, name, module, extra_names) != "legacy":
                continue
            if isinstance(h.get("args"), list):
                hit |= retarget(h, client, exe, base + h["args"][2:])
                continue
            for key in ("command", "bash", "powershell"):
                val = h.get(key)
                if isinstance(val, str):
                    val = rewrite_shell(val, client, (name, *extra_names), module)
                    hit |= val != h[key]
                    h[key] = val
        if hit:
            changed.append(event)
    return changed


def dead_interpreters(*config_paths: str) -> list[str]:
    """Absolute python paths named by hooks in the given JSON files that no longer exist.

    A hook whose interpreter is gone fails at process creation (Windows: 0x80070002), before
    any fail-open code can run, so `doctor` reports it.
    """
    import json

    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key in ("exec", "command"):
                val = node.get(key)
                if key == "command" and not isinstance(node.get("args"), list):
                    continue  # a shell string, not an executable path
                if isinstance(val, str) and os.path.isabs(val) and _is_python(val) and not os.path.isfile(val):
                    if val not in found:
                        found.append(val)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for path in config_paths:
        try:
            with open(path, encoding="utf-8") as f:
                walk(json.load(f))
        except (OSError, ValueError):
            continue
    return found
