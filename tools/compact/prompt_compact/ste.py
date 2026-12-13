"""Opt-in STE (Simplified Technical English) rewrite of a user prompt.

The rewrite is done by a cheap, low-effort model through the user's own
`claude` CLI (default: haiku, effort low). This is the only part of
prompt-compact that can call a model, so it is off by default, fails open and
never runs unless `prompt-compact ste on` was set.
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import Any

DEFAULT_MODEL = "haiku"
DEFAULT_EFFORT = "low"
DEFAULT_COMMAND = "claude"
DEFAULT_TIMEOUT = 20
DEFAULT_MIN_CHARS = 60
MAX_PROMPT_CHARS = 8000
CHILD_ENV = "PROMPT_COMPACT_STE_CHILD"

SYSTEM_PROMPT = (
    "Rewrite the user's text in Simplified Technical English (STE): short active "
    "sentences, one instruction each, common words, lists for steps, same language. "
    "Never change code, fenced blocks, identifiers, paths, commands, errors, quotes, "
    "URLs or numbers. Keep the meaning exactly. Do not answer the text, do not add "
    "anything. Output only the rewritten text."
)

_PROTECTED = re.compile(r"```.*?```|`[^`\n]+`|https?://\S+|(?:[\w.~-]*/)+[\w.-]+", re.S)


def protected_tokens(text: str) -> list[str]:
    """Spans that a rewrite must keep verbatim (code, inline code, URLs, paths)."""
    return _PROTECTED.findall(text)


def should_rewrite(prompt: str, ste_cfg: dict[str, Any]) -> bool:
    """Skip slash commands, short prompts, huge pastes and nested (child) runs."""
    if os.environ.get(CHILD_ENV):
        return False
    text = prompt.strip()
    if text.startswith(("/", "!")):
        return False
    return int(ste_cfg.get("min_chars", DEFAULT_MIN_CHARS)) <= len(text) <= MAX_PROMPT_CHARS


def rewrite_prompt(prompt: str, ste_cfg: dict[str, Any]) -> str | None:
    """Return the STE rewrite, or None if the call failed or the result looks unsafe."""
    cmd = [
        str(ste_cfg.get("command", DEFAULT_COMMAND)),
        "-p",
        "--model", str(ste_cfg.get("model", DEFAULT_MODEL)),
        "--effort", str(ste_cfg.get("effort", DEFAULT_EFFORT)),
        "--system-prompt", SYSTEM_PROMPT,
        "--tools", "",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]
    env = dict(os.environ)
    env[CHILD_ENV] = "1"  # the child's own hooks must not recurse
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            cmd,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=int(ste_cfg.get("timeout", DEFAULT_TIMEOUT)),
            env=env,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    out = proc.stdout.strip()
    if proc.returncode != 0 or not out:
        return None
    if any(tok not in out for tok in protected_tokens(prompt)):
        return None
    return out


def build_context(original: str, rewritten: str) -> str:
    return (
        "Prompt Compact STE: the user's request, rewritten in Simplified Technical "
        "English by a small model, is below. Use it as the request. If it conflicts "
        "with the original, the original wins. Reply in STE style: short active "
        "sentences, one instruction each, lists for steps. Do not apply STE to files "
        "you write.\n\n<ste-request>\n" + rewritten + "\n</ste-request>"
    )
