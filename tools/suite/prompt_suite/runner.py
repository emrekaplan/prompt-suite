"""`python -m prompt_suite run <tool> <args>`: run a tool as `<python> -m prompt_<tool>` (no console scripts)."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys

from . import registry, slash
from .launcher import localize

# `/promptsuite install ...` is not offered: the slash command runs unattended in a chat.
_BLOCKED_SUITE_COMMANDS = {"install", "upgrade", "uninstall", "control"}


# Read-only commands run in the agent. Everything else (on, off, config changes, prune, ...) changes
# guardrail state under ~/.local/share/prompt-*, which Claude Code's sandbox blocks and auto mode refuses
# as self-modification, so the slash command prints the command for the user to run with `!` instead.
_READ_ONLY_FIRST = {
    "status", "doctor", "stats", "tail", "show", "list", "search", "render", "lint", "verify", "timeline",
    "waste", "alerts", "summary", "tools", "routing", "pr-summary", "calculate", "context", "accuracy",
    "calibration", "scan", "redact", "help",
}
_NESTED = {"config", "repo", "rules", "allow", "preset", "ste", "guard", "builtins", "anchor", "budget"}
_READ_ONLY_SECOND = {"show", "list", "status"}


def is_read_only(args: list[str]) -> bool:
    words = [a for a in args if not a.startswith("-")]
    flags = [a for a in args if a.startswith("-")]
    if not words:
        return all(f in ("-V", "--version", "-h", "--help") for f in flags) and bool(flags)
    if words[0] in _READ_ONLY_FIRST:
        return True
    return words[0] in _NESTED and len(words) > 1 and words[1] in _READ_ONLY_SECOND


def terminal_command(module: str, args: list[str]) -> str:
    py = sys.executable
    quoted = f'"{py}"' if " " in py else py
    # Quote user arguments so a pasted command cannot carry shell metacharacters (`;`, `$(...)`, `|`).
    rest = " ".join(a if os.name == "nt" or not a else shlex.quote(a) for a in args)
    return " ".join(x for x in (quoted, "-m", module, rest) if x)


def usage() -> str:
    lines = ["Usage: /promptsuite <tool> <command...>   (CLI: python -m prompt_suite run <tool> <command...>)", ""]
    for tool in registry.PYTHON_TOOLS:
        lines.append(f"  {tool:<10} python -m prompt_{tool} ...   {registry.TOOL_META[tool]['description']}")
    lines.append("  suite      python -m prompt_suite ...      status, doctor, on, off, init")
    lines.append(f"  router     chat plugin, no CLI: {', '.join(slash.ROUTER_SUBS)} (use /promptsuite router <sub> in chat)")
    lines.append("")
    lines.append("Examples: shield on | compact status | estimate doctor | router ste on")
    return "\n".join(lines)


def run_tool(tool: str | None, args: list[str]) -> int:
    if args and args[0] == "--":
        args = args[1:]
    if not tool or tool == "list":
        print(usage())
        return 0
    if tool == "router":
        print("router is a chat plugin with no command line. In Claude Code or Copilot chat use "
              f"`/promptsuite router <{'|'.join(slash.ROUTER_SUBS)}> [args]`.", file=sys.stderr)
        return 2
    if tool == "suite":
        if args and args[0] in _BLOCKED_SUITE_COMMANDS:
            print(localize(f"prompt-suite run: `{args[0]}` is not available here; run `python -m prompt_suite {args[0]}` "
                  "in a terminal."), file=sys.stderr)
            return 2
        module = "prompt_suite"
    elif tool in registry.PYTHON_TOOLS:
        if not registry.tool_installed(tool):
            print(f"prompt-suite run: {tool} is not installed; run `python scripts/install.py` "
                  + localize(f"or `python -m prompt_suite install --only {tool}`."), file=sys.stderr)
            return 1
        module = registry.TOOL_META[tool]["wheel"]
    else:
        print(f"prompt-suite run: unknown tool {tool!r}\n\n{usage()}", file=sys.stderr)
        return 2
    if not is_read_only(args):
        print("prompt-suite run: this command changes PromptSuite settings, so it is not run from the agent "
              "(Claude Code's sandbox blocks the write and auto mode treats it as changing its own guardrails).\n"
              "Run it yourself: in Claude Code type `!` followed by the command, or paste it in a terminal.\n\n"
              f"    {terminal_command(module, args)}", file=sys.stderr)
        return 3
    try:
        return subprocess.run([sys.executable, "-m", module, *args], check=False).returncode
    except OSError as exc:
        print(f"prompt-suite run: {exc}", file=sys.stderr)
        return 127
