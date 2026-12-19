"""0600 SQLite store (WAL) for estimates and calibration, with keyed HMAC hashes.

No prompt text, file contents, or secrets are ever persisted: sessions and prompts are
stored only as keyed HMAC-SHA256 digests alongside numeric predictions and actuals.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import os
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import boundedlog, config, tokens

# Under many concurrent hooks (or a first run that switches the journal mode) SQLite can report
# "database is locked" even after the busy timeout. The hook fails open, so that error used to drop
# the prompt's row without a trace. Retry briefly on lock errors only; other errors still raise.
_LOCK_RETRIES = 8
_LOCK_BACKOFF_S = 0.05


def _retry_locked(fn):
    delay = _LOCK_BACKOFF_S
    for attempt in range(_LOCK_RETRIES):
        try:
            return fn()
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == _LOCK_RETRIES - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 1.0)

SCHEMA = """
CREATE TABLE IF NOT EXISTS estimates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  session_hash TEXT NOT NULL,
  prompt_hash TEXT NOT NULL,
  host TEXT NOT NULL,
  repo TEXT NOT NULL,
  task TEXT NOT NULL,
  effort TEXT NOT NULL,
  pred_fresh INTEGER NOT NULL,
  pred_cached INTEGER NOT NULL,
  pred_out_low INTEGER NOT NULL,
  pred_out_mid INTEGER NOT NULL,
  pred_out_high INTEGER NOT NULL,
  pred_turn INTEGER NOT NULL,
  act_fresh INTEGER,
  act_cached INTEGER,
  act_out INTEGER,
  err_pct REAL,
  warned INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'pending'
);
CREATE INDEX IF NOT EXISTS idx_estimates_session ON estimates(session_hash, status);
CREATE TABLE IF NOT EXISTS calibration (
  scope TEXT PRIMARY KEY,
  n INTEGER NOT NULL,
  token_factor REAL NOT NULL,
  out_p20 REAL NOT NULL,
  out_p50 REAL NOT NULL,
  out_p80 REAL NOT NULL,
  updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS otel_offsets (
  path TEXT PRIMARY KEY,
  inode INTEGER NOT NULL,
  offset INTEGER NOT NULL
);
"""
DEFAULT_CAL = {"scope": "default", "n": 0, "token_factor": 1.0, "out_p20": 1.0, "out_p50": 1.0, "out_p80": 1.0}
GROUPS = {"task": "task", "repo": "repo", "host": "host"}
MIN_SAMPLES = 3
SHRINK = 10
RECENT = 200


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_salt() -> bytes:
    """Return per-install 32-byte salt (0600), creating it atomically if missing."""
    path = config.salt_path()
    corrupt = False
    try:
        raw = path.read_text(encoding="utf-8").strip()
        if raw:
            return bytes.fromhex(raw)
        corrupt = True
    except ValueError:
        corrupt = True
    except OSError:
        pass
    try:
        config.ensure_data_dir()
        salt = os.urandom(32)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".salt-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(salt.hex() + "\n")
            os.chmod(tmp, 0o600)
            if corrupt:
                os.replace(tmp, path)
                return salt
            try:
                os.link(tmp, path)
                return salt
            except FileExistsError:
                raw = path.read_text(encoding="utf-8").strip()
                return bytes.fromhex(raw) if raw else b""
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
    except (OSError, ValueError):
        return b""


def keyed_hash(kind: str, value: str) -> str:
    """Keyed HMAC-SHA256 hex digest (plain SHA-256 if no salt can be stored)."""
    data = f"{kind}\0{value}".encode("utf-8", "replace")
    salt = hash_salt()
    if salt:
        return hmac.new(salt, data, hashlib.sha256).hexdigest()
    return hashlib.sha256(data).hexdigest()


def _precreate_private(target: Path) -> None:
    """Create a new database file as 0600 before SQLite opens it (POSIX only)."""
    if sys.platform != "win32" and not target.exists():
        fd = os.open(str(target), os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0), 0o600)
        os.close(fd)


def connect() -> sqlite3.Connection:
    """Open the database (creating it 0600 with the schema)."""
    config.ensure_data_dir()
    path = config.db_path()
    _precreate_private(path)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    _retry_locked(lambda: conn.execute("PRAGMA journal_mode=WAL"))
    _retry_locked(lambda: conn.executescript(SCHEMA))
    conn.commit()
    if sys.platform != "win32":
        for suffix in ("", "-wal", "-shm"):
            try:
                os.chmod(str(path) + suffix, 0o600)
            except OSError:
                pass
    return conn


def _safe_error_detail(exc: BaseException) -> str:
    if isinstance(exc, OSError):
        err = exc.strerror or "OSError"
        if exc.errno is not None:
            return f"[Errno {exc.errno}] {err}"[:120]
        return err[:120]
    raw = str(exc)
    first_line = raw.splitlines()[0] if raw else ""
    return first_line[:120]


def log_error(where: str, exc: BaseException) -> None:
    """Append a 0600 errors.log line (type and sanitized detail only); never raises."""
    try:
        config.ensure_data_dir()
        boundedlog.append_line(
            config.errors_log_path(), f"{utc_now_iso()} {where}: {type(exc).__name__}: {_safe_error_detail(exc)}"
        )
    except Exception:  # noqa: BLE001
        pass


def read_recent_errors(limit: int = 3) -> list[str]:
    return boundedlog.tail_lines(config.errors_log_path(), limit)


def record_pending(conn: sqlite3.Connection, **f: Any) -> int:
    """Insert a pending estimate row and return its id."""
    params = {"ts": utc_now_iso(), **f}

    def _insert() -> int:
        try:
            cur = conn.execute(
                "INSERT INTO estimates (ts, session_hash, prompt_hash, host, repo, task, effort,"
                " pred_fresh, pred_cached, pred_out_low, pred_out_mid, pred_out_high, pred_turn, warned)"
                " VALUES (:ts, :session_hash, :prompt_hash, :host, :repo, :task, :effort,"
                " :pred_fresh, :pred_cached, :pred_out_low, :pred_out_mid, :pred_out_high, :pred_turn, :warned)",
                params,
            )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        return int(cur.lastrowid or 0)

    return _retry_locked(_insert)


def pending_for(conn: sqlite3.Connection, session_hash: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM estimates WHERE session_hash=? AND status='pending' ORDER BY id DESC LIMIT 1",
        (session_hash,),
    ).fetchone()


def complete(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    fresh: int,
    cached: int,
    out: int,
    status: str = "done",
) -> float:
    """Fill actuals on a pending row; return the signed turn error percentage."""
    predicted = int(row["pred_fresh"]) + int(row["pred_out_mid"])
    actual = fresh + out
    err = round(100.0 * (actual - predicted) / max(predicted, 1), 1)
    conn.execute(
        "UPDATE estimates SET act_fresh=?, act_cached=?, act_out=?, err_pct=?, status=? WHERE id=?",
        (fresh, cached, out, err, status, row["id"]),
    )
    conn.commit()
    return err


def mark(conn: sqlite3.Connection, row: sqlite3.Row, status: str) -> None:
    conn.execute("UPDATE estimates SET status=? WHERE id=?", (status, row["id"]))
    conn.commit()


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    lo = int(idx)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)


def _scope_stats(rows: list[sqlite3.Row]) -> tuple[float, float, float, float]:
    n = len(rows)
    weight = n / (n + SHRINK)
    fresh = [r["act_fresh"] / r["pred_fresh"] for r in rows if r["pred_fresh"] > 0]
    raw = statistics.median(fresh) if fresh else 1.0
    factor = tokens.clamp_factor(1.0 + (raw - 1.0) * weight)
    outs = [r["act_out"] / r["pred_out_mid"] for r in rows if r["pred_out_mid"] > 0]
    if not outs:
        outs = [1.0]
    quant = [1.0 + (_percentile(outs, q) - 1.0) * weight for q in (0.2, 0.5, 0.8)]
    return factor, quant[0], quant[1], quant[2]


def recalibrate(conn: sqlite3.Connection) -> None:
    """Rebuild global, host, and repo calibration from the most recent finished rows."""
    rows = conn.execute(
        "SELECT * FROM estimates WHERE status='done' ORDER BY id DESC LIMIT ?", (RECENT,)
    ).fetchall()
    scopes: dict[str, list[sqlite3.Row]] = {"global": rows}
    for r in rows:
        scopes.setdefault(f"host:{r['host']}", []).append(r)
        scopes.setdefault(f"repo:{r['repo']}", []).append(r)
    conn.execute("DELETE FROM calibration")
    for scope, group in scopes.items():
        factor, p20, p50, p80 = _scope_stats(group)
        conn.execute(
            "INSERT INTO calibration VALUES (?, ?, ?, ?, ?, ?, ?)",
            (scope, len(group), factor, p20, p50, p80, utc_now_iso()),
        )
    conn.commit()


def calibration_for(conn: sqlite3.Connection, host: str, repo: str) -> dict[str, Any]:
    """Most specific calibration with enough samples: repo, then host, then global."""
    for scope in (f"repo:{repo}", f"host:{host}", "global"):
        row = conn.execute("SELECT * FROM calibration WHERE scope=?", (scope,)).fetchone()
        if row and row["n"] >= MIN_SAMPLES:
            return dict(row)
    return dict(DEFAULT_CAL)


def calibration_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT * FROM calibration ORDER BY scope")]


def reset_calibration(conn: sqlite3.Connection) -> int:
    n = conn.execute("DELETE FROM calibration").rowcount
    conn.commit()
    return n


def _cutoff(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def accuracy(conn: sqlite3.Connection, days: int, by: str | None) -> list[dict[str, Any]]:
    """Summarize finished estimates (optionally grouped by task, repo, or host)."""
    col = GROUPS.get(by or "", "")
    rows = conn.execute(
        "SELECT * FROM estimates WHERE status='done' AND ts>=? ORDER BY id", (_cutoff(days),)
    ).fetchall()
    groups: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        groups.setdefault(str(r[col]) if col else "all", []).append(r)
    out = []
    for key, grp in sorted(groups.items()):
        errs = [abs(r["err_pct"]) for r in grp]
        inside = sum(1 for r in grp if r["act_out"] is not None and r["pred_out_low"] <= r["act_out"] <= r["pred_out_high"])
        out.append(
            {
                "group": key,
                "n": len(grp),
                "mean_abs_err_pct": round(sum(errs) / len(errs), 1),
                "median_err_pct": round(statistics.median(r["err_pct"] for r in grp), 1),
                "output_in_range_pct": round(100.0 * inside / len(grp), 1),
            }
        )
    return out


def stats(conn: sqlite3.Connection, days: int | None = None) -> dict[str, int]:
    """Counts by status; with `days`, only estimates from the last N days."""
    where, params = ("WHERE ts>=?", (_cutoff(days),)) if days is not None else ("", ())
    out = {"total": 0}
    for status, count in conn.execute(f"SELECT status, COUNT(*) FROM estimates {where} GROUP BY status", params):
        out[status] = int(count)
        out["total"] += int(count)
    warned_where = f"{where} AND warned=1" if where else "WHERE warned=1"
    out["warned"] = int(conn.execute(f"SELECT COUNT(*) FROM estimates {warned_where}", params).fetchone()[0])
    return out


def tail(conn: sqlite3.Connection, n: int) -> list[dict[str, Any]]:
    cur = conn.execute("SELECT * FROM estimates ORDER BY id DESC LIMIT ?", (n,))
    return [dict(r) for r in reversed(cur.fetchall())]


def prune(conn: sqlite3.Connection, days: int, dry_run: bool = False) -> int:
    if dry_run:
        return int(conn.execute("SELECT COUNT(*) FROM estimates WHERE ts<?", (_cutoff(days),)).fetchone()[0])
    n = conn.execute("DELETE FROM estimates WHERE ts<?", (_cutoff(days),)).rowcount
    conn.commit()
    return n


def latest(conn: sqlite3.Connection, session_hash: str | None) -> sqlite3.Row | None:
    if session_hash:
        row = conn.execute(
            "SELECT * FROM estimates WHERE session_hash=? ORDER BY id DESC LIMIT 1", (session_hash,)
        ).fetchone()
        if row:
            return row
    return conn.execute("SELECT * FROM estimates ORDER BY id DESC LIMIT 1").fetchone()


def get_offset(conn: sqlite3.Connection, path: str) -> tuple[int, int]:
    row = conn.execute("SELECT inode, offset FROM otel_offsets WHERE path=?", (path,)).fetchone()
    return (int(row["inode"]), int(row["offset"])) if row else (0, 0)


def set_offset(conn: sqlite3.Connection, path: str, inode: int, offset: int) -> None:
    conn.execute("INSERT OR REPLACE INTO otel_offsets VALUES (?, ?, ?)", (path, inode, offset))
    conn.commit()

