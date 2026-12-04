"""`prompt_telemetry statusline`: one short line for the Claude Code status bar.

Claude Code runs it after each assistant message with session JSON on stdin. It must be fast and
never fail: it opens the database read-only with a short lock wait, imports nothing, and prints
an empty line on any problem.
"""
import json
import os
import sqlite3
import sys


def line(conn, session_id):
    from .db import local_day_start
    today_usd, today_aiu = conn.execute(
        "SELECT COALESCE(SUM(cost_usd), 0), SUM(ai_units) FROM prompts "
        "WHERE started_at >= ? AND prompt_id NOT LIKE 'cph:%'", (local_day_start(1),)).fetchone()
    parts = [f"today ${today_usd:.2f}" + (f" + {today_aiu:.1f} AIU" if today_aiu else "")]
    if session_id:
        session_usd, route = conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0), "
            "(SELECT route_tier FROM prompts WHERE session_id=? AND route_tier IS NOT NULL "
            " ORDER BY started_at DESC LIMIT 1) FROM prompts WHERE session_id=?",
            (session_id, session_id)).fetchone()
        parts.append(f"session ${session_usd:.2f}")
        if route:
            parts.append(f"last tier {route}")
    return "PT " + " · ".join(parts)


def run(stdin=None, stdout=None):
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    out = ""
    sid = None
    try:  # a bad payload only loses the session part
        raw = stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        sid = payload.get("session_id") if isinstance(payload, dict) else None
    except Exception:  # noqa: BLE001
        sid = None
    try:
        from .db import db_path
        path = db_path()
        if os.path.exists(path):
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=0.5)
            try:
                out = line(conn, sid if isinstance(sid, str) else None)
            finally:
                conn.close()
    except Exception:  # noqa: BLE001 - a status line must never show a traceback
        out = ""
    print(out, file=stdout)
    return 0
