"""Local SQLite stats store, failure raw-output ring buffer, and guard state."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from . import boundedlog, config, secrets
from .tokens import CompactionResult

SCHEMA_VERSION = 1
RAW_RING_LIMIT = 20
GUARD_RETRY_WINDOW_SEC = 600


def _secure_db_files(target: Path) -> None:
    if sys.platform != "win32":
        for candidate in (target, Path(f"{target}-wal"), Path(f"{target}-shm")):
            try:
                os.chmod(candidate, 0o600)
            except OSError:
                pass


def _precreate_private(target: Path) -> None:
    """Create a new database file as 0600 before SQLite opens it (POSIX only)."""
    if sys.platform != "win32" and not target.exists():
        fd = os.open(str(target), os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0), 0o600)
        os.close(fd)


def _connect() -> sqlite3.Connection:
    config.ensure_data_dir()
    target = config.db_path()
    _precreate_private(target)
    conn = sqlite3.connect(str(target), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    _ensure_schema(conn)
    _secure_db_files(target)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    ver = conn.execute("PRAGMA user_version").fetchone()[0]
    if ver < SCHEMA_VERSION:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                surface TEXT NOT NULL,
                command TEXT NOT NULL,
                preset TEXT NOT NULL,
                chars_in INTEGER NOT NULL,
                chars_out INTEGER NOT NULL,
                lines_in INTEGER NOT NULL,
                lines_out INTEGER NOT NULL,
                tokens_in INTEGER NOT NULL,
                tokens_out INTEGER NOT NULL,
                exit_code INTEGER,
                repo TEXT NOT NULL,
                raw_id TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
            CREATE INDEX IF NOT EXISTS idx_events_surface ON events(surface);
            CREATE INDEX IF NOT EXISTS idx_events_command ON events(command);
            """
        )
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()


def init_db() -> Path:
    """Create/upgrade the SQLite database and return its path."""
    path = config.db_path()
    conn = _connect()
    conn.close()
    return path


def schema_version() -> int | None:
    """Read current DB schema version without creating a missing database."""
    path = config.db_path()
    if not path.exists():
        return None
    try:
        conn = sqlite3.connect(str(path), timeout=5.0)
        try:
            return int(conn.execute("PRAGMA user_version").fetchone()[0])
        finally:
            conn.close()
    except sqlite3.Error:  # locked, unreadable or not a database: report "unknown", never crash `--version`
        return None


def record_event(
    *,
    surface: str,
    command: str,
    preset: str,
    chars_in: int,
    chars_out: int,
    lines_in: int,
    lines_out: int,
    tokens_in: int,
    tokens_out: int,
    repo: str,
    exit_code: int | None = None,
    raw_id: str | None = None,
    ts: float | None = None,
) -> int:
    """Insert one compaction event into the local SQLite database."""
    conn = _connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO events (
                ts, surface, command, preset,
                chars_in, chars_out, lines_in, lines_out,
                tokens_in, tokens_out, exit_code, repo, raw_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                time.time() if ts is None else ts,
                surface,
                command,
                preset,
                chars_in,
                chars_out,
                lines_in,
                lines_out,
                tokens_in,
                tokens_out,
                exit_code,
                repo,
                raw_id,
            ),
        )
        conn.commit()
        return int(cur.lastrowid or 0)
    finally:
        conn.close()


def record_result(
    result: CompactionResult,
    *,
    surface: str,
    command: str,
    preset: str,
    repo: str,
    exit_code: int | None = None,
    raw_id: str | None = None,
) -> int:
    """Record one event from a CompactionResult's measured sizes (see `record_event`)."""
    return record_event(
        surface=surface,
        command=command,
        preset=preset,
        chars_in=result.chars_in,
        chars_out=result.chars_out,
        lines_in=result.lines_in,
        lines_out=result.lines_out,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        repo=repo,
        exit_code=exit_code,
        raw_id=raw_id,
    )


def fetch_tail(limit: int = 20) -> list[dict[str, Any]]:
    """Return the most recent compaction events (newest first)."""
    if not config.db_path().exists():
        return []
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM events ORDER BY ts DESC, id DESC LIMIT ?",
            (max(1, limit),),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def fetch_stats(days: int | None = None, group_by: str | None = None) -> dict[str, Any]:
    """Compute aggregate compaction statistics, optionally grouped by dimension."""
    empty: dict[str, Any] = {
        "runs": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "tokens_saved": 0,
        "chars_in": 0,
        "chars_out": 0,
        "pct_saved": 0.0,
        "groups": [],
    }
    if not config.db_path().exists():
        return empty
    where = ""
    params: list[Any] = []
    if days is not None and days > 0:
        where = "WHERE ts >= ?"
        params.append(time.time() - days * 86400)
    conn = _connect()
    try:
        row = conn.execute(
            f"""
            SELECT
                COUNT(*) AS runs,
                COALESCE(SUM(tokens_in), 0) AS tokens_in,
                COALESCE(SUM(tokens_out), 0) AS tokens_out,
                COALESCE(SUM(MAX(0, tokens_in - tokens_out)), 0) AS tokens_saved,
                COALESCE(SUM(chars_in), 0) AS chars_in,
                COALESCE(SUM(chars_out), 0) AS chars_out
            FROM events {where}
            """,
            params,
        ).fetchone()
        runs = int(row["runs"])
        tin = int(row["tokens_in"])
        tout = int(row["tokens_out"])
        tsaved = int(row["tokens_saved"])
        result: dict[str, Any] = {
            "runs": runs,
            "tokens_in": tin,
            "tokens_out": tout,
            "tokens_saved": tsaved,
            "chars_in": int(row["chars_in"]),
            "chars_out": int(row["chars_out"]),
            "pct_saved": round(100.0 * tsaved / tin, 1) if tin > 0 else 0.0,
            "groups": [],
        }
        group_exprs = {
            "surface": "surface",
            "command": "command",
            "repo": "repo",
            "day": "strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime')",
        }
        if group_by in group_exprs:
            expr = group_exprs[group_by]
            grows = conn.execute(
                f"""
                SELECT
                    {expr} AS grp,
                    COUNT(*) AS runs,
                    COALESCE(SUM(tokens_in), 0) AS tokens_in,
                    COALESCE(SUM(tokens_out), 0) AS tokens_out,
                    COALESCE(SUM(MAX(0, tokens_in - tokens_out)), 0) AS tokens_saved
                FROM events {where}
                GROUP BY grp
                ORDER BY tokens_saved DESC, runs DESC, grp ASC
                """,
                params,
            ).fetchall()
            groups = []
            for gr in grows:
                gtin = int(gr["tokens_in"])
                gtsaved = int(gr["tokens_saved"])
                groups.append(
                    {
                        "key": str(gr["grp"]),
                        "runs": int(gr["runs"]),
                        "tokens_in": gtin,
                        "tokens_out": int(gr["tokens_out"]),
                        "tokens_saved": gtsaved,
                        "pct_saved": round(100.0 * gtsaved / gtin, 1) if gtin > 0 else 0.0,
                    }
                )
            result["groups"] = groups
        return result
    finally:
        conn.close()


def _redact_raw_text(text: str) -> str:
    out = text
    for pat in (*secrets.PROVIDER_SECRET_PATTERNS, secrets.US_SSN):
        out = pat.sub("[REDACTED]", out)

    def _mask_assign(m: re.Match[str]) -> str:
        full = m.group(0)
        if "[REDACTED" in full:
            return full
        assert m.lastindex is not None
        s = m.start(m.lastindex) - m.start(0)
        e = m.end(m.lastindex) - m.start(0)
        return full[:s] + "[REDACTED]" + full[e:]

    out = secrets.GENERIC_SECRET_ASSIGN.sub(_mask_assign, out)
    out = secrets.CREDIT_CARD.sub(
        lambda m: "[REDACTED]" if secrets.luhn_valid(m.group(0)) else m.group(0),
        out,
    )
    return out


def save_failure_raw(command: str, exit_code: int, raw_text: str) -> str:
    """Save redacted raw output of a failed command to the 0600 ring buffer (last 20 failures)."""
    config.ensure_data_dir()
    rdir = config.raw_dir()
    rdir.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        os.chmod(rdir, 0o700)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    short = uuid.uuid4().hex[:6]
    raw_id = f"{stamp}-{short}"
    target = rdir / f"{raw_id}.log"
    safe_cmd = _redact_raw_text(command)
    safe_body = _redact_raw_text(raw_text)
    header = f"# command: {safe_cmd}\n# exit_code: {exit_code}\n# saved_at: {stamp}Z\n\n"
    config.atomic_write_text(target, header + safe_body, mode=0o600)
    _prune_raw_ring(rdir)
    return raw_id


def _prune_raw_ring(rdir: Path, limit: int = RAW_RING_LIMIT) -> None:
    files = sorted(rdir.glob("*.log"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    for stale in files[limit:]:
        stale.unlink(missing_ok=True)


def list_raw_failures() -> list[dict[str, Any]]:
    """List saved failure logs (newest first)."""
    rdir = config.raw_dir()
    if not rdir.exists():
        return []
    files = sorted(rdir.glob("*.log"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    out: list[dict[str, Any]] = []
    for f in files:
        cmd = ""
        code = ""
        try:
            with f.open(encoding="utf-8") as fh:
                for _ in range(4):
                    line = fh.readline()
                    if line.startswith("# command: "):
                        cmd = line[len("# command: ") :].strip()
                    elif line.startswith("# exit_code: "):
                        code = line[len("# exit_code: ") :].strip()
        except OSError:
            continue
        out.append(
            {
                "id": f.stem,
                "command": cmd,
                "exit_code": code,
                "bytes": f.stat().st_size,
                "path": str(f),
            }
        )
    return out


def read_raw_failure(raw_id: str | None = None) -> tuple[str, str] | None:
    """Return (raw_id, contents) for a specific or latest saved failure, or None."""
    rdir = config.raw_dir()
    if not rdir.exists():
        return None
    if raw_id:
        safe_id = Path(raw_id).name
        if safe_id != raw_id or "/" in raw_id or "\\" in raw_id or ".." in raw_id:
            return None
        target = rdir / f"{safe_id}.log"
        if not target.exists():
            return None
        return safe_id, target.read_text(encoding="utf-8")
    files = sorted(rdir.glob("*.log"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    if not files:
        return None
    return files[0].stem, files[0].read_text(encoding="utf-8")


def log_error(where: str, exc: BaseException) -> None:
    """Append a bounded 0600 errors.log line (type only, never the message); never raises."""
    try:
        target = config.errors_log_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        boundedlog.append_line(target, f"{stamp} {where}: {type(exc).__name__}")
    except Exception:  # noqa: BLE001 - logging must never break a hook
        pass


def read_recent_errors(limit: int = 3) -> list[str]:
    """Return up to the last `limit` lines of errors.log."""
    return boundedlog.tail_lines(config.errors_log_path(), limit)


def prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_and_clear_guard_retry(text: str, now: float | None = None) -> bool:
    """Return True if this exact prompt was just blocked by guard (retry = intentional bypass)."""
    state_path = config.guard_state_path()
    if not state_path.exists():
        return False
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    ts = float(data.get("ts", 0.0)) if isinstance(data, dict) else 0.0
    cur = time.time() if now is None else now
    if cur - ts > GUARD_RETRY_WINDOW_SEC:
        return False
    if data.get("hash") == prompt_hash(text):
        state_path.unlink(missing_ok=True)
        return True
    return False


def save_guard_block(original: str, compacted: str, now: float | None = None) -> Path:
    """Persist compacted prompt (0600) and hash for retry-bypass detection."""
    out_path = config.guard_output_path()
    config.atomic_write_text(out_path, compacted, mode=0o600)
    state = {
        "hash": prompt_hash(original),
        "ts": time.time() if now is None else now,
        "path": str(out_path),
    }
    config.atomic_write_text(config.guard_state_path(), json.dumps(state), mode=0o600)
    return out_path
