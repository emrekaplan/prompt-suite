"""Read-only live activity collectors: in-flight turns and a unified recent-activity feed.

Only numbers, ids, tool names and categories are returned. No prompt text, previews, commands,
paths or secrets ever leave the stores.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .. import paths
from .data import _ro_connect

IN_FLIGHT_WINDOW_HOURS = 6
FEED_LIMIT = 40
_PER_SOURCE = 25
_SHIELD_TAIL_BYTES = 128 * 1024


def _iso_cutoff(hours: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch_iso(value: float) -> str:
    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _telemetry_rows(conn: sqlite3.Connection, hours: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cutoff = _iso_cutoff(hours)
    open_rows = conn.execute(
        """SELECT substr(prompt_id, 1, 8), client, COALESCE(model, ''), started_at,
                  tool_call_count, input_tokens, output_tokens
           FROM prompts WHERE status = 'open' AND started_at >= ?
           ORDER BY started_at DESC LIMIT ?""",
        (cutoff, _PER_SOURCE),
    ).fetchall()
    recent = conn.execute(
        """SELECT substr(prompt_id, 1, 8), client, COALESCE(model, ''), started_at, status,
                  input_tokens, output_tokens
           FROM prompts WHERE started_at >= ? ORDER BY started_at DESC LIMIT ?""",
        (cutoff, _PER_SOURCE),
    ).fetchall()
    inflight = [
        {
            "tool": "telemetry",
            "id": r[0],
            "client": r[1],
            "model": r[2],
            "since": r[3],
            "tool_calls": int(r[4]),
            "tokens": int(r[5]) + int(r[6]),
        }
        for r in open_rows
    ]
    feed = [
        {
            "tool": "telemetry",
            "ts": r[3],
            "kind": "turn",
            "detail": f"{r[1]} {r[2]} {r[4]}".replace("  ", " ").strip(),
            "tokens": int(r[5]) + int(r[6]),
        }
        for r in recent
    ]
    return inflight, feed


def _estimate_rows(conn: sqlite3.Connection, hours: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cutoff = _iso_cutoff(hours)
    pending = conn.execute(
        """SELECT id, host, task, ts, pred_turn FROM estimates
           WHERE status = 'pending' AND ts >= ? ORDER BY ts DESC LIMIT ?""",
        (cutoff, _PER_SOURCE),
    ).fetchall()
    recent = conn.execute(
        """SELECT ts, host, task, status, pred_turn, warned FROM estimates
           WHERE ts >= ? ORDER BY ts DESC LIMIT ?""",
        (cutoff, _PER_SOURCE),
    ).fetchall()
    inflight = [
        {"tool": "estimate", "id": str(r[0]), "client": r[1], "model": r[2], "since": r[3], "tool_calls": 0, "tokens": int(r[4])}
        for r in pending
    ]
    feed = [
        {
            "tool": "estimate",
            "ts": r[0],
            "kind": "estimate",
            "detail": f"{r[1]} {r[2]} {r[3]}" + (" warned" if r[5] else ""),
            "tokens": int(r[4]),
        }
        for r in recent
    ]
    return inflight, feed


def _compact_feed(conn: sqlite3.Connection, hours: int) -> list[dict[str, Any]]:
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).timestamp()
    rows = conn.execute(
        "SELECT ts, surface, tokens_in, tokens_out FROM events WHERE ts >= ? ORDER BY ts DESC LIMIT ?",
        (cutoff, _PER_SOURCE),
    ).fetchall()
    return [
        {
            "tool": "compact",
            "ts": _epoch_iso(float(r[0])),
            "kind": "compaction",
            "detail": f"{r[1]} saved {max(int(r[2]) - int(r[3]), 0)}",
            "tokens": max(int(r[2]) - int(r[3]), 0),
        }
        for r in rows
    ]


def _shield_feed(events_file: Path, hours: int) -> list[dict[str, Any]]:
    if not events_file.is_file():
        return []
    try:
        with events_file.open("rb") as fh:
            end = fh.seek(0, os.SEEK_END)
            start = max(0, end - _SHIELD_TAIL_BYTES)
            fh.seek(start)
            raw = fh.read()
    except OSError:
        return []
    lines = raw.decode("utf-8", "replace").splitlines()
    if start > 0:
        lines = lines[1:]  # drop potentially truncated leading line
    lines = lines[-200:]
    cutoff = _iso_cutoff(hours)
    out: list[dict[str, Any]] = []
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict) or not isinstance(ev.get("ts"), str) or ev["ts"] < cutoff:
            continue
        out.append(
            {
                "tool": "shield",
                "ts": ev["ts"],
                "kind": str(ev.get("action") or "event"),
                "detail": f"{ev.get('category') or 'unknown'} {ev.get('rule_id') or ''}".strip(),
                "tokens": 0,
            }
        )
    return out[-_PER_SOURCE:]


def _flightlog_rows(conn: sqlite3.Connection, hours: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cutoff = _iso_cutoff(hours)
    open_rows = conn.execute(
        """SELECT substr(flight_id, 1, 8), client, COALESCE(branch, ''), started_at, event_count
           FROM flights WHERE status = 'open' AND flight_id <> 'system' AND ended_at >= ?
           ORDER BY ended_at DESC LIMIT ?""",
        (cutoff, _PER_SOURCE),
    ).fetchall()
    recent = conn.execute(
        """SELECT ts, client, kind, COALESCE(tool_name, ''), COALESCE(status, '')
           FROM events WHERE ts >= ? ORDER BY seq DESC LIMIT ?""",
        (cutoff, _PER_SOURCE),
    ).fetchall()
    inflight = [
        {"tool": "flightlog", "id": str(r[0]), "client": str(r[1]), "model": str(r[2]), "since": str(r[3]), "tool_calls": int(r[4]), "tokens": 0}
        for r in open_rows
    ]
    feed = [
        {
            "tool": "flightlog",
            "ts": str(r[0]),
            "kind": str(r[2]),
            "detail": f"{r[1]} {r[3]} {r[4]}".replace("  ", " ").strip(),
            "tokens": 0,
        }
        for r in recent
    ]
    return inflight, feed


def collect_activity(*, hours: int = IN_FLIGHT_WINDOW_HOURS, limit: int = FEED_LIMIT) -> dict[str, Any]:
    """Return `{"in_flight": [...], "feed": [...]}` from whichever stores exist (all read-only)."""
    in_flight: list[dict[str, Any]] = []
    feed: list[dict[str, Any]] = []

    stores = (
        (paths.telemetry_home() / "promptsuite-telemetry.db", _telemetry_rows),
        (paths.estimate_home() / "promptsuite-estimate.db", _estimate_rows),
        (paths.flightlog_home() / "index.db", _flightlog_rows),
    )
    for db_file, reader in stores:
        conn = _ro_connect(db_file)
        if conn is None:
            continue
        try:
            fl, fd = reader(conn, hours)
        except sqlite3.Error:
            continue
        finally:
            conn.close()
        in_flight += fl
        feed += fd

    conn = _ro_connect(paths.compact_home() / "promptsuite-compact.db")
    if conn is not None:
        try:
            feed += _compact_feed(conn, hours)
        except sqlite3.Error:
            pass
        finally:
            conn.close()

    feed += _shield_feed(paths.shield_home() / "events.jsonl", hours)
    feed.sort(key=lambda e: e["ts"], reverse=True)
    in_flight.sort(key=lambda e: e["since"], reverse=True)
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "in_flight": in_flight,
        "feed": feed[:limit],
    }
