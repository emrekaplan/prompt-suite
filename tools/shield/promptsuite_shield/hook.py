"""Claude Code and GitHub Copilot CLI hook handler for PromptSuite Shield.

Fail-open by default (errors logged to 0600 errors.log, exit 0), with opt-in
fail-closed config mode. Never persists raw secrets or raw prompts.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from . import clipboard, config, rules, store
from .launcher import localize

_COPILOT_SHELL_TOOLS = {"bash", "shell", "run_in_terminal", "terminal", "powershell"}
_CLAUDE_FILE_TOOLS = {"Read", "Write", "Edit", "MultiEdit", "Grep", "Glob"}
_CLAUDE_WRITE_TOOLS = {"Write", "Edit", "MultiEdit"}
_COPILOT_FILE_TOOLS = {"view", "read_file", "create", "edit", "write_file", "grep", "glob"}
_COPILOT_WRITE_TOOLS = {"create", "edit", "write_file"}


def _record_findings(
    findings: list[rules.Finding],
    *,
    client: str,
    surface: str,
    action: str,
    repo: str,
) -> None:
    seen: set[tuple[str, str]] = set()
    for f in findings:
        key = (f.rule_id, f.fingerprint)
        if key in seen:
            continue
        seen.add(key)
        try:
            store.append_event(
                client=client,
                surface=surface,
                action=action,
                rule_id=f.rule_id,
                category=f.category,
                severity=f.severity,
                repo=repo,
                fp=f.fingerprint,
            )
        except Exception as exc:  # noqa: BLE001
            store.log_error("append_event", exc)


def _format_finding_summary(findings: list[rules.Finding]) -> str:
    items: list[str] = []
    seen: set[tuple[str, str]] = set()
    for f in findings:
        key = (f.rule_id, f.fingerprint)
        if key in seen:
            continue
        seen.add(key)
        items.append(f"{f.rule_id} ({f.label}, fp={f.fingerprint})")
    return ", ".join(items[:5]) + (f" (+{len(items) - 5} more)" if len(items) > 5 else "")


def _handle_prompt(prompt: str, *, client: str, repo: str, cfg: dict[str, Any]) -> str | None:
    """Evaluate outbound prompt. Returns block reason string, or None to allow."""
    if not cfg.get("enabled") or not cfg.get("surfaces", {}).get("prompts", True):
        return None
    redacted = rules.redact_text(prompt, cfg)
    if not redacted.findings:
        return None

    has_high = any(f.severity == "high" for f in redacted.findings)
    if not has_high and store.check_and_clear_retry(prompt):
        _record_findings(redacted.findings, client=client, surface="prompt", action="override", repo=repo)
        return None

    out_path = store.save_redacted_prompt(redacted.text)
    copied = False
    if cfg.get("copy_redacted"):
        try:
            clipboard.write_clipboard(redacted.text)
            copied = True
        except clipboard.ClipboardError:
            copied = False

    if not has_high:
        store.record_soft_retry(prompt, window_sec=int(cfg.get("retry_window_sec", config.DEFAULT_RETRY_WINDOW_SEC)))

    _record_findings(redacted.findings, client=client, surface="prompt", action="block", repo=repo)

    summary = _format_finding_summary(redacted.findings)
    where = "copied to clipboard and saved to" if copied else "saved to"
    if has_high:
        guidance = (
            "Paste the redacted prompt, allowlist a false positive with "
            + localize("`python -m promptsuite_shield allow add --fingerprint <fp>`, or bypass once with PROMPTSUITE_SHIELD=0.")
        )
    else:
        win = int(cfg.get("retry_window_sec", config.DEFAULT_RETRY_WINDOW_SEC))
        guidance = f"Paste the redacted prompt, or re-submit unchanged within {win}s to send anyway."
    return f"PromptSuite Shield blocked outbound prompt ({summary}). Redacted copy {where} {out_path}. {guidance}"


SKIP_PERMISSIONS_RULE = "cmd_skip_permissions"


def _resolve_tool_action(findings: list[rules.Finding], cfg: dict[str, Any]) -> str:
    default_action = str(cfg.get("tool_action", "ask"))
    rule_actions = cfg.get("rule_actions", {})
    for f in findings:
        if f.rule_id == SKIP_PERMISSIONS_RULE and cfg.get("skip_permissions", "block") == "block":
            return "deny"
        action = rule_actions.get(f.rule_id, default_action)
        if action == "deny":
            return "deny"
    return "ask"


def _extract_write_strings(tool_input: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    for key in ("content", "new_string", "new_str", "file_text", "text"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            texts.append(val)
    edits = tool_input.get("edits")
    if isinstance(edits, list):
        for item in edits:
            if isinstance(item, dict):
                val = item.get("new_string") or item.get("new_str")
                if isinstance(val, str) and val:
                    texts.append(val)
    return texts


def _extract_file_path(tool_input: dict[str, Any]) -> str | None:
    for key in ("file_path", "path", "filePath"):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            return val
    return None


def _evaluate_tool(
    *,
    is_shell: bool,
    is_file: bool,
    is_write: bool,
    tool_input: dict[str, Any],
    client: str,
    repo: str,
    cfg: dict[str, Any],
) -> tuple[str, str] | None:
    """Return (decision, reason) where decision is 'ask' or 'deny', or None if allowed."""
    if not cfg.get("enabled") or not cfg.get("surfaces", {}).get("tools", True):
        return None

    findings: list[rules.Finding] = []
    if is_shell:
        cmd = tool_input.get("command")
        if isinstance(cmd, str) and cmd.strip():
            findings.extend(rules.check_shell_command(cmd, cfg))
    if is_file:
        fpath = _extract_file_path(tool_input)
        if fpath:
            findings.extend(rules.check_file_path(fpath, cfg, write=is_write))
        if is_write:
            for chunk in _extract_write_strings(tool_input):
                findings.extend(rules.scan_text(chunk, cfg, path=fpath))

    if not findings:
        return None
    action = _resolve_tool_action(findings, cfg)
    _record_findings(findings, client=client, surface="tool", action=action, repo=repo)
    summary = _format_finding_summary(findings)
    verb = "denied" if action == "deny" else "flagged for confirmation"
    reason = f"PromptSuite Shield {verb} tool call ({summary})."
    return action, reason


def handle_claude_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Process a Claude Code hook JSON payload. Returns JSON response dict or None."""
    event = payload.get("hook_event_name")
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    repo = config.detect_repo(cwd)
    cfg = config.effective_config(config.load_config(), repo=repo)

    if event == "UserPromptSubmit":
        prompt = payload.get("prompt")
        if not isinstance(prompt, str) or not prompt:
            return None
        reason = _handle_prompt(prompt, client="claude", repo=repo, cfg=cfg)
        if reason is None:
            return None
        return {"decision": "block", "reason": reason}

    if event == "PreToolUse":
        tool_name = str(payload.get("tool_name") or "")
        tool_input = payload.get("tool_input")
        if not isinstance(tool_input, dict):
            return None
        verdict = _evaluate_tool(
            is_shell=(tool_name == "Bash"),
            is_file=(tool_name in _CLAUDE_FILE_TOOLS),
            is_write=(tool_name in _CLAUDE_WRITE_TOOLS),
            tool_input=tool_input,
            client="claude",
            repo=repo,
            cfg=cfg,
        )
        if verdict is None:
            return None
        decision, reason = verdict
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        }
    return None


def _parse_copilot_args(raw_args: Any) -> dict[str, Any] | None:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def handle_copilot_payload(payload: dict[str, Any], event_name: str | None = None) -> dict[str, Any] | None:
    """Process a GitHub Copilot CLI hook JSON payload. Returns JSON response dict or None."""
    event = event_name or payload.get("hookEventName") or payload.get("event")
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    repo = config.detect_repo(cwd)
    cfg = config.effective_config(config.load_config(), repo=repo)

    if event == "userPromptSubmitted":
        prompt = payload.get("prompt")
        if not isinstance(prompt, str) or not prompt:
            return None
        reason = _handle_prompt(prompt, client="copilot", repo=repo, cfg=cfg)
        if reason is None:
            return None
        return {"permissionDecision": "deny", "permissionDecisionReason": reason}

    if event == "preToolUse":
        tool_name = str(payload.get("toolName") or "").lower()
        args_dict = _parse_copilot_args(payload.get("toolArgs"))
        if args_dict is None:
            return None
        verdict = _evaluate_tool(
            is_shell=(tool_name in _COPILOT_SHELL_TOOLS),
            is_file=(tool_name in _COPILOT_FILE_TOOLS),
            is_write=(tool_name in _COPILOT_WRITE_TOOLS),
            tool_input=args_dict,
            client="copilot",
            repo=repo,
            cfg=cfg,
        )
        if verdict is None:
            return None
        decision, reason = verdict
        return {"permissionDecision": decision, "permissionDecisionReason": reason}
    return None


def _fail_closed_response(client: str, event: str | None) -> dict[str, Any]:
    msg = "PromptSuite Shield encountered an internal error and fail_closed is enabled (see errors.log)."
    if client == "claude":
        if event == "PreToolUse":
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "ask",
                    "permissionDecisionReason": msg,
                }
            }
        return {"decision": "block", "reason": msg}
    decision = "ask" if event == "preToolUse" else "deny"
    return {"permissionDecision": decision, "permissionDecisionReason": msg}


def run_hook(argv: list[str], stdin_text: str | None = None) -> int:
    """Entrypoint for `python -m promptsuite_shield hook <claude|copilot> [event]`. Always exits 0."""
    client = argv[0] if argv else ""
    event_hint = argv[1] if len(argv) > 1 else None
    try:
        raw = sys.stdin.read() if stdin_text is None else stdin_text
        if not raw.strip():
            return 0
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return 0
        if client == "claude":
            event_hint = payload.get("hook_event_name") if isinstance(payload.get("hook_event_name"), str) else event_hint
            response = handle_claude_payload(payload)
        elif client == "copilot":
            response = handle_copilot_payload(payload, event_name=event_hint)
        else:
            response = None
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
    except BaseException as exc:  # noqa: BLE001
        store.log_error(f"hook:{client or 'unknown'}", exc)
        try:
            cfg = config.load_config()
            if cfg.get("fail_closed") and not config.env_bypass() and client in {"claude", "copilot"}:
                sys.stdout.write(json.dumps(_fail_closed_response(client, event_hint)) + "\n")
                sys.stdout.flush()
        except BaseException:  # noqa: BLE001
            pass
    return 0
