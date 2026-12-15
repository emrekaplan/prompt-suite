"""The `/promptsuite <tool> <args>` slash command for Claude Code and GitHub Copilot CLI.

One user-level skill per host. It tells the agent to run
`<absolute python> -m prompt_suite run <tool> <args>`, which dispatches to
`<python> -m prompt_<tool> <args>`. No console-script exe is involved, and the interpreter
path is absolute so it resolves inside the Copilot sandbox. Router has no CLI (it is a chat
plugin), so the skill maps `router <sub>` onto the router plugin's own skills.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import paths

NAME = "promptsuite"
MARKER = "<!-- managed by prompt-suite: `python -m prompt_suite init --apply` rewrites this file -->"
PYTHON_TOOLS = ("shield", "compact", "estimate", "telemetry", "library", "suite")
ROUTER_SUBS = ("eco", "balanced", "smart", "off", "ste", "strategy")


def skill_dir(host: str) -> Path:
    base = paths.claude_config_dir() if host == "claude" else paths.copilot_home_dir()
    return base / "skills" / NAME


def skill_path(host: str) -> Path:
    return skill_dir(host) / "SKILL.md"


def render(python: str | None = None) -> str:
    py = os.path.abspath(sys.executable) if python is None else python
    quoted = f'"{py}"' if " " in py else py
    allowed = "" if " " in py else f"allowed-tools: Bash({py} -m prompt_suite run:*)\n"
    return f"""---
name: {NAME}
description: Run a PromptSuite tool command, e.g. `/promptsuite shield on`, `/promptsuite compact status`, `/promptsuite router ste on`.
argument-hint: "<tool> <command...>  (shield, compact, estimate, telemetry, library, suite, router)"
disable-model-invocation: true
{allowed}---
{MARKER}

PromptSuite command. Requested: `$ARGUMENTS`

The first word is the tool. The rest is that tool's own command line.

**Python tools** (`{"`, `".join(PYTHON_TOOLS)}`): run exactly this one command with your shell
tool and show its output as is. Add nothing else.

    {quoted} -m prompt_suite run <tool> <args>

- Examples: `/promptsuite shield on` runs `... run shield on`;
  `/promptsuite compact status` runs `... run compact status`.
- Do not run it if the arguments contain anything but letters, digits, spaces and
  `- _ . / = : , @`. Ask the user instead.
- On PowerShell, put `&` in front of the quoted path.
- Commands that change settings (`on`, `off`, `config ...`, `prune`, ...) are not run by `run`: it prints
  the exact command and exits with code 3. Show that command to the user and tell them to run it
  themselves (in Claude Code type `!` and paste it). Never run it another way: not outside the sandbox,
  not with `-m prompt_<tool>` directly, not by editing the config files.
- If the output says a tool is not installed, show it and stop.

**router** has no command line. It is a chat plugin. Map the second word to the router skill
of the same name and follow that skill with the remaining words as its arguments:
`{"`, `".join(ROUTER_SUBS)}`. Examples: `/promptsuite router ste on` follows the router `ste`
skill with `on`; `/promptsuite router strategy balanced` follows `strategy` with `balanced`.
If the router plugin is not installed, say so.

If no tool is given, or the tool is unknown, run `{quoted} -m prompt_suite run list` and show the output.
"""


def install(hosts: tuple[str, ...] = ("claude", "copilot"), *, apply: bool = True) -> dict[str, str]:
    """Write the skill for each host. Returns {host: path}. Dry run writes nothing."""
    out: dict[str, str] = {}
    for host in hosts:
        path = skill_path(host)
        out[host] = str(path)
        if apply:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, render(), mode=0o644)
    return out


def remove(hosts: tuple[str, ...] = ("claude", "copilot")) -> dict[str, bool]:
    """Delete the skill we wrote. A file without our marker is the user's own and stays."""
    out: dict[str, bool] = {}
    for host in hosts:
        path = skill_path(host)
        removed = False
        try:
            if path.is_file() and MARKER in path.read_text(encoding="utf-8"):
                path.unlink()
                removed = True
                try:
                    path.parent.rmdir()
                except OSError:
                    pass
        except OSError:
            removed = False
        out[host] = removed
    return out


def hosts_for(claude: bool, copilot: bool) -> tuple[str, ...]:
    """No host flag means both, like the tools' own `init`."""
    if claude or copilot:
        return tuple(h for h, on in (("claude", claude), ("copilot", copilot)) if on)
    return ("claude", "copilot")
