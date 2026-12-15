"""Claude Code and GitHub Copilot CLI hook handlers for PromptSuite Estimate.

Hooks are advisory only: they never block, never add model context, and always exit 0.
The prompt is hashed (keyed HMAC) for matching and is never stored.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from . import actuals, config, discover, forecast, store


def _session_id(payload: dict[str, Any], cwd: str | None) -> str:
    for key in ("session_id", "sessionId"):
        if isinstance(payload.get(key), str) and payload[key]:
            return payload[key]
    return f"cwd:{cwd or ''}"


def _predict(payload: dict[str, Any], host: str) -> str | None:
    """Forecast a submitted prompt, store a pending row, and return the advisory text."""
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return None
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    repo = config.detect_repo(cwd)
    cfg = config.effective_config(config.load_config(), repo=repo)
    if not cfg["enabled"]:
        return None
    root = discover.repo_root(cwd)
    transcript = payload.get("transcript_path") if isinstance(payload.get("transcript_path"), str) else None
    conn = store.connect()
    try:
        cal = store.calibration_for(conn, host, repo)
        report = forecast.build(
            prompt,
            host=host,
            root=root,
            cwd=Path(cwd).resolve() if cwd else root,
            window=cfg["context_window"],
            cal=cal,
            session_fill=actuals.session_fill(transcript) if host == "claude" else None,
        )
        found = forecast.breaches(report, cfg["thresholds"])
        show = cfg["advisory"] == "always" or (cfg["advisory"] == "warn" and bool(found))
        store.record_pending(
            conn,
            session_hash=store.keyed_hash("session", _session_id(payload, cwd)),
            prompt_hash=store.keyed_hash("prompt", prompt),
            host=host,
            repo=repo,
            task=report["task"],
            effort=report["effort"],
            pred_fresh=report["input"]["fresh"],
            pred_cached=report["input"]["cached"],
            pred_out_low=report["output"]["low"],
            pred_out_mid=report["output"]["mid"],
            pred_out_high=report["output"]["high"],
            pred_turn=report["turn"]["mid"],
            warned=int(show),
        )
    finally:
        conn.close()
    if not show:
        return None
    text = forecast.summary(report)
    return text + (" | " + "; ".join(found) if found else "")


def _finish(payload: dict[str, Any], host: str, event: str) -> None:
    """Match the pending row of this session with real usage and recalibrate."""
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    cfg = config.effective_config(config.load_config(), repo=config.detect_repo(cwd))
    if not cfg["enabled"]:
        return
    conn = store.connect()
    try:
        row = store.pending_for(conn, store.keyed_hash("session", _session_id(payload, cwd)))
        if row is None:
            return
        if host == "claude":
            transcript = payload.get("transcript_path")
            used = actuals.turn_actuals(transcript if isinstance(transcript, str) else None)
        else:
            used = actuals.read_otel(conn, os.environ.get("COPILOT_OTEL_FILE_EXPORTER_PATH"))
        if used is None:
            store.mark(conn, row, "uncalibrated")
            return
        status = "failed" if event == "StopFailure" else "done"
        store.complete(conn, row, fresh=used["fresh"], cached=used["cached"], out=used["out"], status=status)
        store.recalibrate(conn)
    finally:
        conn.close()


def handle_claude_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Process a Claude Code hook payload; returns a JSON response or None."""
    event = payload.get("hook_event_name")
    if event == "UserPromptSubmit":
        text = _predict(payload, "claude")
        return {"systemMessage": text} if text else None
    if event in ("Stop", "StopFailure"):
        _finish(payload, "claude", str(event))
    return None


def handle_copilot_payload(payload: dict[str, Any], event: str | None) -> dict[str, Any] | None:
    """Process a Copilot CLI hook payload; never denies, never prints."""
    if event == "userPromptSubmitted":
        _predict(payload, "copilot")
    elif event in ("agentStop", "sessionEnd"):
        _finish(payload, "copilot", event)
    return None


def run_hook(argv: list[str], stdin_text: str | None = None) -> int:
    """Entrypoint for `python -m promptsuite_estimate hook <claude|copilot> [event]`. Always exits 0."""
    client = argv[0] if argv else ""
    hint = argv[1] if len(argv) > 1 else None
    try:
        if config.env_flag() is False:
            return 0
        raw = sys.stdin.read() if stdin_text is None else stdin_text
        payload = json.loads(raw) if raw.strip() else None
        if not isinstance(payload, dict):
            return 0
        response = None
        if client == "claude":
            response = handle_claude_payload(payload)
        elif client == "copilot":
            response = handle_copilot_payload(payload, hint or payload.get("hookEventName"))
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
    except BaseException as exc:  # noqa: BLE001
        store.log_error(f"hook:{client or 'unknown'}", exc)
    return 0
