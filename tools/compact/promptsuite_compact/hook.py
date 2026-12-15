"""Thin fail-open hook entrypoint for Claude Code and GitHub Copilot CLI."""

from __future__ import annotations

import json
import sys
from typing import Any

from . import clipboard, config, rewrite, secrets, ste, store
from . import text as text_mod
from .tokens import estimate_tokens, format_tokens

_COPILOT_SHELL_TOOLS = {"bash", "shell", "run_in_terminal", "terminal", "powershell"}


def _handle_guard(prompt: str, cwd: str | None, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Evaluate opt-in oversized-paste guardrail. Returns block payload or None to allow."""
    if config.env_guard_bypass():
        return None
    guard = cfg.get("guard", {})
    if not isinstance(guard, dict) or not guard.get("enabled"):
        return None
    max_tokens = int(guard.get("max_tokens", config.DEFAULT_GUARD_MAX_TOKENS))
    est_in = estimate_tokens(prompt)
    if est_in <= max_tokens:
        return None
    if secrets.has_secret_or_pii(prompt):
        return None
    if store.check_and_clear_guard_retry(prompt):
        return None

    preset = str(guard.get("preset", cfg.get("preset", "balanced")))
    result = text_mod.compact_text(prompt, preset=preset)
    if result.tokens_saved <= 0:
        return None

    out_path = store.save_guard_block(prompt, result.text)
    copied = False
    if guard.get("copy"):
        try:
            clipboard.write_clipboard(result.text)
            copied = True
        except clipboard.ClipboardError:
            copied = False

    try:
        store.record_result(
            result,
            surface="guard",
            command="guard",
            preset=preset,
            repo=config.detect_repo(cwd),
        )
    except Exception as exc:  # noqa: BLE001 - never fail the hook on stats write
        store.log_error("hook:guard-stats", exc)

    where = "copied to clipboard and saved to" if copied else "saved to"
    reason = (
        f"PromptSuite Compact guardrail: ~{format_tokens(result.tokens_in)} -> "
        f"~{format_tokens(result.tokens_out)} tokens (-{result.pct_saved:.0f}%). "
        f"Compacted prompt {where} {out_path}. "
        f"Paste the compacted version, or re-submit unchanged to send raw."
    )
    return {"decision": "block", "reason": reason}


def _handle_ste(prompt: str, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Opt-in STE rewrite (Claude Code only): add the rewritten request as context."""
    ste_cfg = cfg.get("ste", {})
    if config.env_ste_bypass() or not isinstance(ste_cfg, dict) or not ste_cfg.get("enabled"):
        return None
    if not ste.should_rewrite(prompt, ste_cfg):
        return None
    if secrets.has_secret_or_pii(prompt):
        return None
    rewritten = ste.rewrite_prompt(prompt, ste_cfg)
    if not rewritten or rewritten == prompt.strip():
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": ste.build_context(rewritten),
        }
    }


def handle_claude_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Process a Claude Code hook JSON payload. Returns JSON response dict or None."""
    event = payload.get("hook_event_name")
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    repo = config.detect_repo(cwd)
    cfg = config.effective_config(config.load_config(), repo=repo)

    if event == "PreToolUse":
        if not cfg.get("enabled"):
            return None
        if payload.get("tool_name") != "Bash":
            return None
        tool_input = payload.get("tool_input")
        if not isinstance(tool_input, dict):
            return None
        cmd = tool_input.get("command")
        if not isinstance(cmd, str):
            return None
        plan = rewrite.plan_rewrite(cmd, disabled_commands=cfg.get("disabled_commands", []))
        if plan is None:
            return None
        updated = dict(tool_input)
        updated["command"] = plan.rewritten
        # Intentionally omit permissionDecision so Claude Code keeps normal permission checks.
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "updatedInput": updated,
            }
        }

    if event == "UserPromptSubmit":
        prompt = payload.get("prompt")
        if not isinstance(prompt, str) or not prompt:
            return None
        block = _handle_guard(prompt, cwd, cfg)
        if block is not None:
            return block
        return _handle_ste(prompt, cfg)

    return None


def handle_copilot_payload(payload: dict[str, Any], event_name: str | None = None) -> dict[str, Any] | None:
    """Process a GitHub Copilot CLI hook JSON payload. Returns JSON response dict or None."""
    event = event_name or payload.get("hookEventName") or payload.get("event")
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    repo = config.detect_repo(cwd)
    cfg = config.effective_config(config.load_config(), repo=repo)

    if event == "preToolUse":
        if not cfg.get("enabled"):
            return None
        tool_name = str(payload.get("toolName") or "").lower()
        if tool_name not in _COPILOT_SHELL_TOOLS:
            return None
        raw_args = payload.get("toolArgs")
        was_str = False
        if isinstance(raw_args, str):
            was_str = True
            try:
                args_dict = json.loads(raw_args)
            except ValueError:
                return None
        elif isinstance(raw_args, dict):
            args_dict = dict(raw_args)
        else:
            return None
        if not isinstance(args_dict, dict):
            return None
        cmd = args_dict.get("command")
        if not isinstance(cmd, str):
            return None
        plan = rewrite.plan_rewrite(cmd, disabled_commands=cfg.get("disabled_commands", []))
        if plan is None:
            return None
        args_dict["command"] = plan.rewritten
        return {"modifiedArgs": json.dumps(args_dict) if was_str else args_dict}

    if event == "userPromptSubmitted":
        prompt = payload.get("prompt")
        if not isinstance(prompt, str) or not prompt:
            return None
        block = _handle_guard(prompt, cwd, cfg)
        if block is None:
            return None
        return {"permissionDecision": "deny", "permissionDecisionReason": block["reason"]}

    return None


def run_hook(argv: list[str], stdin_text: str | None = None) -> int:
    """Entrypoint for `python -m promptsuite_compact hook <claude|copilot> [event]`. Always exits 0."""
    try:
        raw = sys.stdin.read() if stdin_text is None else stdin_text
        if not raw.strip():
            return 0
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return 0
        client = argv[0] if argv else ""
        response: dict[str, Any] | None = None
        if client == "claude":
            response = handle_claude_payload(payload)
        elif client == "copilot":
            event = argv[1] if len(argv) > 1 else None
            response = handle_copilot_payload(payload, event_name=event)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
    except BaseException as exc:  # noqa: BLE001 - hooks must always fail open and exit 0
        store.log_error("hook", exc)
    return 0
