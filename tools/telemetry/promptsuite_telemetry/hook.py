"""Thin hook entry point: stdlib-only, never prints, never fails the turn."""
import json
import sys

_SUMMARY_EVENTS = ("Stop", "agentStop")


def _seal(event):
    """Seal new prompts into the hash chain and, at session end, copy the head to the configured anchor."""
    from . import db, integrity
    conn = db.connect()
    try:
        integrity.seal(conn)
        if event in ("SessionEnd", "sessionEnd"):
            integrity.write_anchor(conn)
    finally:
        conn.close()


def run(argv):
    try:
        from . import settings
        if settings.env_bypass():
            return 0
        cfg = settings.load()
        if not settings.enabled(cfg):
            return 0  # recording turned off with `python -m promptsuite_telemetry off`
        client = argv[0] if argv else ""
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if settings.store() == "jsonl":
            if client == "claude":  # Copilot needs SQLite: its OTel traces are joined in the database
                from . import jsonl_store
                jsonl_store.handle_claude_hook(payload)
        elif client == "claude":
            from . import claude
            claude.handle_hook(payload)
        elif client == "copilot":
            from . import copilot
            copilot.handle_hook(payload, argv[1] if len(argv) > 1 else None)
        event = payload.get("hook_event_name") if isinstance(payload, dict) else None
        if settings.store() != "jsonl":
            _seal(event or (argv[1] if len(argv) > 1 else None))
        if settings.summary_formats(cfg) and (event in _SUMMARY_EVENTS or argv[1:2] == ["agentStop"]):
            from . import summary
            summary.refresh_auto()
    except BaseException as e:  # noqa: BLE001 - a hook must always exit 0
        try:
            from . import db
            db.log_error(f"hook {argv[:1]}: {e!r}")
        except BaseException:
            pass
    return 0
