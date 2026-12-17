from __future__ import annotations

import contextlib
import getpass
import json
import os
import re
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sqlite3: Any
try:  # Missing from some hand-built Pythons; settings.store() then falls back to prompts.jsonl.
    import sqlite3
except ImportError:  # pragma: no cover - exercised by forcing PROMPTSUITE_TELEMETRY_STORE=jsonl
    sqlite3 = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  session_id  TEXT PRIMARY KEY,
  client      TEXT NOT NULL,
  cwd TEXT, repo TEXT, git_branch TEXT, username TEXT,
  started_at  TEXT NOT NULL,
  ended_at    TEXT, end_reason TEXT
);
CREATE TABLE IF NOT EXISTS prompts (
  prompt_id      TEXT PRIMARY KEY,
  session_id     TEXT NOT NULL REFERENCES sessions(session_id),
  client         TEXT NOT NULL,
  trace_id       TEXT,
  kind           TEXT NOT NULL DEFAULT 'user',
  prompt_preview TEXT,
  prompt_sha256  TEXT,
  started_at     TEXT NOT NULL,
  ended_at       TEXT,
  latency_ms     INTEGER,
  status         TEXT NOT NULL DEFAULT 'open',
  model          TEXT,
  llm_call_count INTEGER NOT NULL DEFAULT 0,
  tool_call_count INTEGER NOT NULL DEFAULT 0,
  input_tokens   INTEGER NOT NULL DEFAULT 0,
  output_tokens  INTEGER NOT NULL DEFAULT 0,
  cache_read_tokens  INTEGER NOT NULL DEFAULT 0,
  cache_write_tokens INTEGER NOT NULL DEFAULT 0,
  ai_units       REAL,
  feedback_score INTEGER,
  feedback_note TEXT,
  error_type TEXT
);
CREATE INDEX IF NOT EXISTS ix_prompts_session ON prompts(session_id, started_at);
CREATE INDEX IF NOT EXISTS ix_prompts_started ON prompts(started_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_prompts_trace ON prompts(trace_id) WHERE trace_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS llm_calls (
  call_key   TEXT PRIMARY KEY,
  prompt_id  TEXT NOT NULL REFERENCES prompts(prompt_id),
  client     TEXT NOT NULL,
  model      TEXT, ts TEXT, duration_ms INTEGER,
  is_subagent INTEGER NOT NULL DEFAULT 0,
  input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
  cache_read_tokens INTEGER NOT NULL DEFAULT 0, cache_write_tokens INTEGER NOT NULL DEFAULT 0,
  cache_write_1h_tokens INTEGER NOT NULL DEFAULT 0,
  tool_uses  INTEGER NOT NULL DEFAULT 0,
  nano_aiu   INTEGER, status TEXT NOT NULL DEFAULT 'unknown'
);
CREATE INDEX IF NOT EXISTS ix_calls_prompt ON llm_calls(prompt_id);
CREATE TABLE IF NOT EXISTS file_offsets (
  path TEXT PRIMARY KEY, kind TEXT NOT NULL,
  byte_offset INTEGER NOT NULL DEFAULT 0, inode INTEGER, size INTEGER,
  discarding_line INTEGER NOT NULL DEFAULT 0, updated_at TEXT
);
-- Helper tables (not in the plan's five): dedupe tool calls and keep root-span totals for the cross-check.
CREATE TABLE IF NOT EXISTS tool_calls (
  call_key TEXT PRIMARY KEY, prompt_id TEXT NOT NULL REFERENCES prompts(prompt_id),
  status TEXT NOT NULL DEFAULT 'unknown', name TEXT, ts TEXT, ended_at TEXT, duration_ms INTEGER
);
CREATE INDEX IF NOT EXISTS ix_tools_prompt ON tool_calls(prompt_id);
CREATE TABLE IF NOT EXISTS otel_roots (
  trace_id TEXT PRIMARY KEY, input_tokens INTEGER, output_tokens INTEGER
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

# Stable, versioned views for external tools (sqlite3 CLI, notebooks, BI tools) and `python -m promptsuite_telemetry sql`.
# Contract: within a views_version, columns are only ever added, never renamed or removed. A removal
# happens only in a major release and bumps VIEWS_VERSION (2.0.0 removed every money column; 5.0.0 removed the route_* columns). Prompt previews are left out; `day` is the local calendar date.
VIEWS_VERSION = 3
VIEWS = {
    "v_prompts": """
SELECT p.prompt_id, p.session_id, p.client, s.repo, s.git_branch, p.started_at, p.ended_at,
       date(p.started_at, 'localtime') AS day, p.status, p.kind, p.model, p.latency_ms,
       p.llm_call_count, p.tool_call_count, p.input_tokens, p.output_tokens,
       p.cache_read_tokens, p.cache_write_tokens,
       p.input_tokens + p.output_tokens + p.cache_read_tokens + p.cache_write_tokens AS total_tokens,
       p.ai_units,
       p.feedback_score, p.feedback_note,
       p.error_type, s.username
FROM prompts p LEFT JOIN sessions s ON s.session_id = p.session_id
WHERE NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')""",
    "v_llm_calls": """
SELECT c.call_key, c.prompt_id, c.client, s.repo, c.model, c.ts, date(c.ts, 'localtime') AS day,
       c.duration_ms, c.is_subagent, c.status, c.input_tokens, c.output_tokens, c.cache_read_tokens,
       c.cache_write_tokens, c.cache_write_1h_tokens, c.tool_uses, c.nano_aiu / 1e9 AS ai_units
FROM llm_calls c JOIN prompts p ON p.prompt_id = c.prompt_id
LEFT JOIN sessions s ON s.session_id = p.session_id""",
    "v_tool_calls": """
SELECT t.call_key, t.prompt_id, p.client, s.repo, t.name, t.status, t.ts, t.ended_at, t.duration_ms,
       p.started_at AS prompt_started_at, date(p.started_at, 'localtime') AS day
FROM tool_calls t JOIN prompts p ON p.prompt_id = t.prompt_id
LEFT JOIN sessions s ON s.session_id = p.session_id""",
    "v_daily": """
SELECT day, client, COUNT(*) AS prompts, SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens,
       SUM(cache_read_tokens) AS cache_read_tokens, SUM(cache_write_tokens) AS cache_write_tokens,
       SUM(total_tokens) AS total_tokens, SUM(ai_units) AS ai_units,
       ROUND(AVG(latency_ms) / 1000.0, 1) AS avg_latency_s,
       SUM(status = 'error') AS failed_prompts
FROM v_prompts GROUP BY day, client""",
}

# Bump when SCHEMA, VIEWS or a column migration changes; connect() upgrades older databases.
SCHEMA_VERSION = 14
PROMPT_TOTALS_SCHEMA_VERSION = 4
READ_CHUNK_BYTES = 64 * 1024
MAX_JSONL_LINE_BYTES = 2 * 1024 * 1024


WINDOWS = os.name == "nt"


def _default_home(name: str) -> str:
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
        return os.path.join(base, name)
    return os.path.expanduser("~/.local/share/" + name)


def home() -> str:
    """Data directory: $PROMPTSUITE_TELEMETRY_HOME, else %LOCALAPPDATA%\\promptsuite-telemetry on Windows,
    else ~/.local/share/promptsuite-telemetry (Linux and macOS)."""
    return os.environ.get("PROMPTSUITE_TELEMETRY_HOME") or _default_home("promptsuite-telemetry")


def db_path() -> str:
    """`promptsuite-telemetry.db` inside the data directory."""
    return os.path.join(home(), "promptsuite-telemetry.db")


def otel_dir() -> str:
    return os.path.join(home(), "otel")


def error_log_path() -> str:
    return os.path.join(home(), "errors.log")


def ensure_dirs():
    for d in (home(), otel_dir()):
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)


# Binary on Windows so the C runtime never turns "\n" into "\r\n" under our byte offsets.
_OPEN_FLAGS = getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0)


def private_open(path: str, flags: int, mode: int = 0o600) -> int:
    """os.open that creates the file owner-only from the start, whatever the process umask.
    (On Windows the mode only sets read-only or not; the per-user profile folder's ACLs keep it private.)"""
    return os.open(path, flags | _OPEN_FLAGS, mode)


def sqlite_uri(path: str, mode: str = "ro") -> str:
    """A SQLite URI that works for Windows paths (drive letters, backslashes) too."""
    return f"{Path(os.path.abspath(path)).as_uri()}?mode={mode}"


_LOG_MAX_BYTES = 64 * 1024
_LOG_KEEP_BYTES = 32 * 1024
_LOG_MAX_LINE = 1000


def _append_bounded_log(path: str, line: str) -> None:
    clean = line.replace("\r", " ").replace("\n", " ")[:_LOG_MAX_LINE]
    fd = private_open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(clean + "\n")
    os.chmod(path, 0o600)
    if os.path.getsize(path) > _LOG_MAX_BYTES:
        with open(path, "rb") as rf:
            data = rf.read()
        tail = data[-_LOG_KEEP_BYTES:]
        nl = tail.find(b"\n")
        if nl != -1:
            tail = tail[nl + 1:]
        tfd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".log-", suffix=".tmp")
        try:
            with os.fdopen(tfd, "wb") as wf:
                wf.write(tail)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise


def log_error(msg: str):
    try:
        ensure_dirs()
        _append_bounded_log(error_log_path(), f"{now_iso()} {msg}")
    except Exception:  # noqa: BLE001, S110 - logging must never break a hook
        pass


def hash_salt() -> bytes | None:
    """Per-install secret used to key prompt hashes; None if the data dir is not writable."""
    path = os.path.join(home(), "hash_salt")
    try:
        ensure_dirs()
        try:
            fd = private_open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except FileExistsError:
            with open(path, "rb") as f:
                return f.read().strip() or None
        with os.fdopen(fd, "wb") as f:
            f.write(os.urandom(32).hex().encode())
        with open(path, "rb") as f:
            return f.read().strip() or None
    except OSError:
        return None


def secure_files():
    base = db_path()
    for p in (base, base + "-wal", base + "-shm"):
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass


def capture_mode() -> str:
    mode = os.environ.get("PROMPTSUITE_TELEMETRY_CAPTURE")
    if not mode:
        try:
            with open(os.path.join(home(), "config.json"), encoding="utf-8") as f:
                mode = json.load(f).get("capture")
        except Exception:
            mode = None
    return mode if mode in ("off", "preview") else "preview"


def _add_column(conn, table, column, ddl):
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        except sqlite3.OperationalError as e:  # a concurrent hook may have added it first
            if "duplicate column" not in str(e).lower():
                raise


def init_db(conn):
    """Create or upgrade the schema. Safe to run repeatedly."""
    previous = conn.execute("PRAGMA user_version").fetchone()[0]
    conn.executescript(SCHEMA)
    from . import integrity
    conn.executescript(integrity.SCHEMA)
    _add_column(conn, "sessions", "username", "TEXT")  # NULL for rows recorded before username logging: never guessed
    _add_column(conn, "prompts", "feedback_score", "INTEGER")
    _add_column(conn, "prompts", "feedback_note", "TEXT")
    _add_column(conn, "prompts", "error_type", "TEXT")
    _add_column(conn, "llm_calls", "status", "TEXT NOT NULL DEFAULT 'unknown'")
    _add_column(conn, "tool_calls", "status", "TEXT NOT NULL DEFAULT 'unknown'")
    _add_column(conn, "tool_calls", "name", "TEXT")
    _add_column(conn, "tool_calls", "ts", "TEXT")
    _add_column(conn, "tool_calls", "ended_at", "TEXT")
    _add_column(conn, "tool_calls", "duration_ms", "INTEGER")
    _add_column(conn, "file_offsets", "discarding_line", "INTEGER NOT NULL DEFAULT 0")
    conn.execute("PRAGMA journal_mode=WAL")
    rebuild = not _HAS_DROP_COLUMN and _has_money(conn)
    if rebuild:  # dropping a parent table needs FK checks off; the pragma is a no-op inside a transaction
        conn.execute("PRAGMA foreign_keys=OFF")
    try:
        with tx(conn):
            for name in reversed(VIEWS):  # views may still name the money columns dropped below
                conn.execute(f"DROP VIEW IF EXISTS {name}")
            _drop_money(conn, rebuild)
            create_views(conn)
            if previous < PROMPT_TOTALS_SCHEMA_VERSION:
                for (pid,) in conn.execute("SELECT prompt_id FROM prompts").fetchall():
                    recompute_prompt(conn, pid)
    finally:
        if rebuild:
            conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


# Removed columns: money in 2.0.0 (schema 9), the Prompt Router route_* fields in 5.0.0 (schema 14).
# Telemetry measures tokens only, never money, and Prompt Router no longer exists.
_MONEY_COLUMNS = {"llm_calls": ("cost_usd", "price_id"), "prompts": ("cost_usd", "cost_incomplete", "cost_basis", "route_strategy", "route_tier", "route_effort", "route_escalated")}


def _columns(conn, table) -> set:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _has_money(conn) -> bool:
    return any(set(cols) & _columns(conn, t) for t, cols in _MONEY_COLUMNS.items())


# Oldest SQLite the queries run on: UPSERT needs 3.24, window functions 3.25. `doctor` checks it.
MIN_SQLITE = (3, 25)

# ALTER TABLE ... DROP COLUMN arrived in SQLite 3.35; older builds rebuild the table instead.
_HAS_DROP_COLUMN = sqlite3 is not None and sqlite3.sqlite_version_info >= (3, 35)


def _rebuild_table(conn, table):
    """Copy a table into a fresh one built from SCHEMA, keeping only the columns SCHEMA still has."""
    ddl = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \((.*?)\n\);", SCHEMA, re.S)
    assert ddl, table
    conn.execute(f"DROP TABLE IF EXISTS _new_{table}")
    conn.execute(f"CREATE TABLE _new_{table} ({ddl.group(1)})")
    keep = ", ".join(c for c in _columns(conn, f"_new_{table}") if c in _columns(conn, table))
    conn.execute(f"INSERT INTO _new_{table} ({keep}) SELECT {keep} FROM {table}")
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"ALTER TABLE _new_{table} RENAME TO {table}")
    for index in re.findall(rf"CREATE (?:UNIQUE )?INDEX IF NOT EXISTS \w+ ON {table}\(.*?;", SCHEMA):
        conn.execute(index)


def _drop_money(conn, rebuild: bool = False):
    """Drop the price table and money columns of a database from before 2.0.0."""
    for table, cols in _MONEY_COLUMNS.items():
        if not set(cols) & _columns(conn, table):
            continue
        if rebuild:
            _rebuild_table(conn, table)
        else:
            for col in set(cols) & _columns(conn, table):
                conn.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
    conn.execute("DROP TABLE IF EXISTS prices")
    conn.execute("DELETE FROM meta WHERE key='prices_sha256'")


def create_views(conn):
    """(Re)create the public views; dependants first so DROP never hits a view still in use."""
    for name in reversed(VIEWS):
        conn.execute(f"DROP VIEW IF EXISTS {name}")
    for name, sql in VIEWS.items():
        conn.execute(f"CREATE VIEW {name} AS {sql}")
    conn.execute("INSERT INTO meta (key, value) VALUES ('views_version', ?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(VIEWS_VERSION),))


def connect_readonly():
    """Read-only connection for user-supplied SQL: the file is opened mode=ro and query_only is set."""
    path = db_path()
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    conn = connect()  # make sure the schema and views are current
    conn.close()
    ro = sqlite3.connect(sqlite_uri(path), uri=True, timeout=5, isolation_level=None)
    ro.execute("PRAGMA query_only=ON")
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
    ro.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY)
    return ro


def _needs_init(conn) -> bool:
    return conn.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION


def connect(create: bool = True) -> sqlite3.Connection:
    path = db_path()
    fresh = not os.path.exists(path)
    if fresh:
        if not create:
            raise FileNotFoundError(path)
        ensure_dirs()
        # Pin recording to the default (off) before the file exists; otherwise settings would
        # read the new database as a pre-1.8.0 install and start recording on its own.
        from . import settings
        settings.mark_new_install()
    if fresh:  # create owner-only before SQLite opens it; -wal/-shm inherit the main file's mode
        os.close(private_open(path, os.O_WRONLY | os.O_CREAT))
    conn = sqlite3.connect(path, timeout=5, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    if fresh or _needs_init(conn):
        init_db(conn)
    secure_files()
    return conn


def _rollback(conn):
    """Best-effort ROLLBACK that never masks the error being handled."""
    if conn.in_transaction:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass


@contextlib.contextmanager
def tx(conn):
    """One write transaction. Safe on a long-lived connection (the MCP server keeps one open):

    - already inside a transaction (an implicit one from a legacy-mode connection, an outer
      `tx`, or one a failed COMMIT left open): join it with a SAVEPOINT instead of failing with
      "cannot start a transaction within a transaction";
    - a failed COMMIT (busy, I/O, constraint) rolls back, so the connection is not left open."""
    if conn.in_transaction:
        conn.execute("SAVEPOINT pt_tx")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK TO pt_tx")
            conn.execute("RELEASE pt_tx")
            raise
        conn.execute("RELEASE pt_tx")
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        _rollback(conn)
        raise


# ---- time helpers -------------------------------------------------------

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def ns_to_iso(ns: int) -> str:
    sec, rem = divmod(int(ns), 1_000_000_000)
    dt = datetime.fromtimestamp(sec, timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{rem // 1_000_000:03d}Z"


def now_iso() -> str:
    return ns_to_iso(time.time_ns())


def to_ns(v) -> int | None:
    """Accepts OTLP nano strings, [sec, nanos] pairs, epoch s/ms/us/ns numbers, and ISO strings."""
    if v is None or v == "":
        return None
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return int(v[0]) * 1_000_000_000 + int(v[1])
    if isinstance(v, str):
        s = v.strip()
        try:
            v = float(s) if ("." in s or "e" in s.lower()) else int(s)
        except ValueError:
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            except ValueError:
                return None
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            delta = dt - _EPOCH  # integer math: float timestamps can lose a millisecond
            return ((delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds) * 1000
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    a = abs(v)
    if a >= 1e17:
        return int(v)
    if a >= 1e14:
        return int(v * 1_000)
    if a >= 1e11:
        return int(v * 1_000_000)
    return int(v * 1_000_000_000)


def local_day_start(days: int) -> str:
    """UTC ISO time of local midnight at the start of the last `days` calendar days (today included).

    Daily reports group by local date, so their window must start on a local day boundary;
    mktime applies the local DST rules for that date."""
    start = date.today() - timedelta(days=days - 1)
    return ns_to_iso(int(time.mktime(start.timetuple())) * 1_000_000_000)


def local_date_start(day: date) -> str:
    """UTC ISO time of local midnight at the start of `day`."""
    return ns_to_iso(int(time.mktime(day.timetuple())) * 1_000_000_000)


def window(days: int | None = None, since: date | None = None, until: date | None = None):
    """(start, end) UTC ISO bounds for a report: `since`/`until` are local dates (both inclusive)
    and win over `days`; None means unbounded. end is exclusive."""
    if since is None and until is None:
        return (local_day_start(days) if days else None), None
    if since and until and since > until:
        raise ValueError("--since is after --until")
    return (local_date_start(since) if since else None,
            local_date_start(until + timedelta(days=1)) if until else None)


def norm_ts(v) -> str | None:
    ns = to_ns(v)
    return ns_to_iso(ns) if ns is not None else None


def add_seconds(iso: str, seconds: float) -> str:
    ns = to_ns(iso)
    if ns is None:
        raise ValueError(f"not a timestamp: {iso!r}")
    return ns_to_iso(ns + int(seconds * 1e9))


def ms_between(a: str | None, b: str | None) -> int | None:
    na, nb = to_ns(a), to_ns(b)
    if na is None or nb is None:
        return None
    return max(0, (nb - na) // 1_000_000)


# ---- shared writes ------------------------------------------------------

def current_user() -> str | None:
    """Who is running the prompt: PROMPTSUITE_TELEMETRY_USER if set, else the OS login name.

    The OS login is the default because it is the identity the operating system already vouches for
    and it is available on Linux, macOS and Windows without extra tools. git user.name / user.email
    are free text that anyone can change per repository, so they are a poor basis for evidence."""
    override = (os.environ.get("PROMPTSUITE_TELEMETRY_USER") or "").strip()
    if override:
        return override[:200]
    try:
        name = getpass.getuser()
    except Exception:  # no passwd entry, e.g. a container running as an unmapped uid
        return None
    return (name or "").strip()[:200] or None


def upsert_session(conn, session_id, client, started_at=None, cwd=None, repo=None, branch=None, username=None):
    """The first recorded username of a session wins: later events never rewrite who started it.
    username=None means the current user; pass "" to record none (migrating records of unknown origin)."""
    conn.execute(
        """INSERT INTO sessions (session_id, client, cwd, repo, git_branch, username, started_at)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(session_id) DO UPDATE SET
             cwd=COALESCE(excluded.cwd, cwd), repo=COALESCE(excluded.repo, repo),
             git_branch=COALESCE(excluded.git_branch, git_branch),
             username=COALESCE(username, excluded.username)""",
        (session_id, client, cwd, repo, branch, current_user() if username is None else (username or None),
         started_at or now_iso()),
    )


CALL_COLS = ("call_key", "prompt_id", "client", "model", "ts", "duration_ms", "is_subagent",
             "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
             "cache_write_1h_tokens", "tool_uses", "nano_aiu", "status")
_UPSERT_CALL = (
    f"INSERT INTO llm_calls ({', '.join(CALL_COLS)}) VALUES ({', '.join('?' * len(CALL_COLS))}) "
    "ON CONFLICT(call_key) DO UPDATE SET "
    + ", ".join(f"{c}=excluded.{c}" for c in CALL_COLS if c != "call_key")
)


def upsert_call(conn, d: dict):
    d = {"duration_ms": None, "is_subagent": 0, "input_tokens": 0, "output_tokens": 0,
         "cache_read_tokens": 0, "cache_write_tokens": 0, "cache_write_1h_tokens": 0,
         "tool_uses": 0, "nano_aiu": None, "model": None, "ts": None, "status": "unknown", **d}
    conn.execute(_UPSERT_CALL, tuple(d[c] for c in CALL_COLS))


def recompute_prompt(conn, prompt_id: str):
    """Prompt totals are always derived from llm_calls / tool_calls. ai_units (Copilot's own usage
    unit) is set only when calls report it."""
    n, i, o, cr, cw, ncount, aiu = conn.execute(
        """SELECT COUNT(*), COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0),
                  COALESCE(SUM(cache_read_tokens),0), COALESCE(SUM(cache_write_tokens),0),
                  COUNT(nano_aiu), COALESCE(SUM(nano_aiu),0)
           FROM llm_calls WHERE prompt_id=?""", (prompt_id,)).fetchone()
    tools = conn.execute("SELECT COUNT(*) FROM tool_calls WHERE prompt_id=?", (prompt_id,)).fetchone()[0]
    top = conn.execute(
        """SELECT model FROM llm_calls WHERE prompt_id=? AND model IS NOT NULL
           GROUP BY model ORDER BY SUM(output_tokens) DESC LIMIT 1""", (prompt_id,)).fetchone()
    conn.execute(
        """UPDATE prompts SET llm_call_count=?, tool_call_count=?, input_tokens=?, output_tokens=?,
             cache_read_tokens=?, cache_write_tokens=?, ai_units=?, model=? WHERE prompt_id=?""",
        (n, tools, i, o, cr, cw, (aiu / 1e9) if ncount else None, top[0] if top else None, prompt_id))


# ---- incremental file reads --------------------------------------------

def ingest_file(conn, path: str, kind: str, handler, max_bytes: int | None = None,
                budget_s: float | None = None, batch_lines: int = 500) -> int:
    """Feed new complete lines to handler(lines); the offset advances in the same transaction.

    Resets to offset 0 if the file shrank or its inode changed. Oversized incomplete lines are
    skipped incrementally across calls. Returns lines processed.
    """
    deadline = time.monotonic() + budget_s if budget_s else None
    st = os.stat(path)
    row = conn.execute(
        "SELECT byte_offset, inode, size, discarding_line FROM file_offsets WHERE path=?", (path,)
    ).fetchone()
    offset = 0
    discarding_line = False
    if row and row[1] == st.st_ino and st.st_size >= (row[2] or 0) and st.st_size >= row[0]:
        offset = row[0]
        discarding_line = bool(row[3])
    with open(path, "rb") as f:
        f.seek(offset)
        data = _read_available(f, max_bytes, deadline)
    read_limited = max_bytes is not None and len(data) == max_bytes
    if deadline is not None and time.monotonic() >= deadline and st.st_size > offset + len(data):
        read_limited = True

    done = 0
    pos = offset
    if discarding_line:
        end = data.find(b"\n")
        if end < 0:
            if data:
                with tx(conn):
                    _set_offset(conn, path, kind, offset + len(data), st, discarding_line=True)
            return 0
        pos += end + 1
        data = data[end + 1:]
        discarding_line = False

    data_offset = pos
    end = data.rfind(b"\n")
    complete = data[:end + 1] if end >= 0 else b""
    trailing = data[end + 1:] if end >= 0 else data
    lines = complete.split(b"\n")[:-1] if complete else []
    if not lines:
        if trailing and (len(trailing) >= MAX_JSONL_LINE_BYTES or read_limited):
            pos += len(trailing)
            discarding_line = True
            log_error(f"ingest skipped incomplete line in {path} at a bounded read limit")
        with tx(conn):
            _set_offset(conn, path, kind, pos, st, discarding_line=discarding_line)
        return 0
    for start in range(0, len(lines), batch_lines):
        chunk = lines[start:start + batch_lines]
        pos += sum(len(x) + 1 for x in chunk)
        with tx(conn):
            handler([x.decode("utf-8", "replace") for x in chunk])
            _set_offset(conn, path, kind, pos, st)
        done += len(chunk)
        if deadline and time.monotonic() > deadline:
            break
    if trailing and (len(trailing) >= MAX_JSONL_LINE_BYTES or read_limited) \
            and pos == data_offset + len(complete):
        pos += len(trailing)
        discarding_line = True
        with tx(conn):
            _set_offset(conn, path, kind, pos, st, discarding_line=True)
        log_error(f"ingest skipped incomplete line in {path} at a bounded read limit")
    return done


def _read_available(f, max_bytes: int | None, deadline: float | None) -> bytes:
    chunks = []
    total = 0
    while max_bytes is None or total < max_bytes:
        if deadline is not None and time.monotonic() >= deadline:
            break
        size = READ_CHUNK_BYTES if max_bytes is None else min(READ_CHUNK_BYTES, max_bytes - total)
        chunk = f.read(size)
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


def _set_offset(conn, path, kind, offset, st, discarding_line=False):
    conn.execute(
        """INSERT INTO file_offsets
           (path, kind, byte_offset, inode, size, discarding_line, updated_at) VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(path) DO UPDATE SET kind=excluded.kind, byte_offset=excluded.byte_offset,
             inode=excluded.inode, size=excluded.size, discarding_line=excluded.discarding_line,
             updated_at=excluded.updated_at""",
        (path, kind, offset, st.st_ino, st.st_size, int(discarding_line), now_iso()))
