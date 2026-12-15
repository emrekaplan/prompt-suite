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


def py_cmd(module: str, *rest: str) -> str:
    """Copy-pasteable `<abs python> -m <module> ...` for hints shown to the user.

    A bare `python` on PATH can be a different interpreter than the one the tools were installed
    into, so hints name the interpreter that is actually running. Paths with spaces are quoted
    (PowerShell call operator on Windows, shell quoting elsewhere).
    """
    exe = python_exe()
    if os.name == "nt":
        head = f"& {_ps_quote(exe)}" if re.search(r"[\s'&()]", exe) else exe
        tail = " ".join(a if re.fullmatch(r"[\w.=:/\\-]+", a) else _ps_quote(a) for a in ("-m", module, *rest))
        return f"{head} {tail}"
    return shlex.join([exe, "-m", module, *rest])


_HINT_RE = re.compile(r"\bpython -m (promptsuite(?:_\w+)?|pip)\b")


def localize(text: str) -> str:
    """Rewrite `python -m <module>` in a hint to the interpreter that is actually running."""
    return _HINT_RE.sub(lambda m: py_cmd(m.group(1)), text)


def shell_join(argv: list[str]) -> str:
    """Quote argv for one command string (Windows rules on nt, POSIX rules elsewhere)."""
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def exec_hook(module: str, client: str, *rest: str) -> tuple[str, list[str]]:
    """(executable, args) for a hook entry: python, ['-m', module, 'hook', client, ...]."""
    return python_exe(), ["-m", module, "hook", client, *rest]


def use_powershell() -> bool:
    """Copilot CLI hooks on Windows use the documented `powershell` field (not `exec`/`args`)."""
    return os.name == "nt"


def _ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def ps_command(exe: str, args: list[str]) -> str:
    """PowerShell call-operator string: & 'C:\\path with spaces\\python.exe' -m mod hook copilot event."""
    return "& " + " ".join([_ps_quote(exe), *(a if re.fullmatch(r"[\w.-]+", a) else _ps_quote(a) for a in args)])


def copilot_hook_entry(module: str, event: str, timeout: int = 5) -> dict[str, Any]:
    """One Copilot CLI hook entry: `powershell` on Windows, `exec`/`args` elsewhere."""
    exe, args = exec_hook(module, "copilot", event)
    if use_powershell():
        return {"type": "command", "powershell": ps_command(exe, args), "timeoutSec": timeout}
    return {"type": "command", "exec": exe, "args": args, "timeoutSec": timeout}


def modernize_copilot_entry(hook: Any, module: str) -> bool:
    """On Windows, rewrite our exec/args Copilot entry to the `powershell` form. True if changed."""
    if not use_powershell() or not isinstance(hook, dict):
        return False
    args = hook.get("args")
    exe = hook.get("exec")
    if not (isinstance(exe, str) and isinstance(args, list) and _is_python(exe)):
        return False
    if args[:4] != ["-m", module, "hook", "copilot"]:
        return False
    hook.pop("exec")
    hook.pop("args")
    hook["powershell"] = ps_command(exe, [str(a) for a in args])
    return True


def _is_python(exe: Any) -> bool:
    if not isinstance(exe, str):
        return False
    base = os.path.basename(exe.replace("\\", "/")).lower()
    return base.startswith("python") or base in ("py", "py.exe", "pythonw.exe")


def classify_hook(hook: Any, client: str, module: str) -> str | None:
    """Return 'current' if `hook` runs `<python> -m <module> hook <client>`, else None (not ours).

    Shell-form strings (`command`, `bash`, `powershell`) are recognised too.
    """
    if not isinstance(hook, dict):
        return None
    args = hook.get("args")
    exe = hook.get("command") if client == "claude" else hook.get("exec")
    if isinstance(args, list) and _is_python(exe) and args[:4] == ["-m", module, "hook", client]:
        return "current"
    for key in ("command", "bash", "powershell"):
        val = hook.get(key)
        if isinstance(val, str) and f"-m {module} hook {client}" in val:
            return "current"
    return None


def modernize_hooks_map(hooks: Any, client: str, module: str) -> list[str]:
    """On Windows, rewrite our Copilot exec/args entries in `hooks` (event -> entries) to `powershell`.

    Returns the events changed. Other entries and fields are left alone.
    """
    changed: list[str] = []
    if client != "copilot" or not isinstance(hooks, dict):
        return changed
    for event, items in hooks.items():
        if isinstance(items, list) and any(modernize_copilot_entry(h, module) for h in items):
            changed.append(event)
    return changed


_PS_EXE_RE = re.compile(r"^&\s+'((?:[^']|'')+)'")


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
            ps = node.get("powershell")
            if isinstance(ps, str):
                m = _PS_EXE_RE.match(ps)
                if m:
                    val = m.group(1).replace("''", "'")
                    if os.path.isabs(val) and _is_python(val) and not os.path.isfile(val) and val not in found:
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
