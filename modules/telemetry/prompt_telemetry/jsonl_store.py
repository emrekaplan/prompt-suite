"""SQLite-free storage: one JSON line per finished prompt in `prompts.jsonl`.

Used when this Python has no sqlite3 module (or PROMPT_TELEMETRY_STORE=jsonl). It records Claude
Code prompts from the same hooks and transcripts; Copilot needs SQLite because its OTel traces are
joined in the database. Open prompts and transcript offsets live in `jsonl_state.json`, guarded by
a lock file so concurrent hooks do not lose updates. `import jsonl` moves the records into SQLite.
"""
import contextlib
import json
import os
import time

from . import db, settings
from .claude import CLIENT, assistant_call, error_type, git_info, parse_route
from .redact import preview, sha256

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:  # Linux and macOS
    msvcrt = None  # type: ignore[assignment]

PROMPT_COLS = ("prompt_id", "session_id", "client", "status", "kind", "started_at", "ended_at", "latency_ms",
               "model", "llm_call_count", "tool_call_count", "input_tokens", "output_tokens",
               "cache_read_tokens", "cache_write_tokens", "ai_units",
               "route_strategy", "route_tier", "route_effort", "route_escalated",
               "feedback_score", "feedback_note", "error_type", "prompt_preview", "repo", "git_branch", "username")
_TOKENS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "cache_write_1h_tokens")


# Hooks run with a 5 s timeout; give up before the host kills the hook. POSIX flock needs no limit:
# the kernel releases it when the holder exits.
LOCK_TIMEOUT_S = 3.0


def records_path() -> str:
    return os.path.join(db.home(), "prompts.jsonl")


def _state_path() -> str:
    return os.path.join(db.home(), "jsonl_state.json")


@contextlib.contextmanager
def _locked():
    db.ensure_dirs()
    fd = db.private_open(os.path.join(db.home(), "jsonl.lock"), os.O_WRONLY | os.O_CREAT)
    try:
        if fcntl:
            fcntl.flock(fd, fcntl.LOCK_EX)
        elif msvcrt:  # Windows: lock the first byte, retrying for a bounded time
            deadline = None  # read the clock only when the lock is busy
            while True:
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    now = time.monotonic()
                    deadline = deadline or now + LOCK_TIMEOUT_S
                    if now >= deadline:
                        db.log_error(f"jsonl.lock still held after {LOCK_TIMEOUT_S}s; giving up")
                        raise TimeoutError("jsonl.lock is held by another process") from None
                    time.sleep(0.05)
        yield
    finally:
        if msvcrt and not fcntl:  # pragma: no cover - Windows wants an explicit unlock
            with contextlib.suppress(OSError):
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        os.close(fd)  # closing releases the lock


def _load_state() -> dict:
    try:
        with open(_state_path(), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    state.setdefault("open", {})
    state.setdefault("offsets", {})
    return state


def _save_state(state: dict):
    tmp = f"{_state_path()}.tmp-{os.getpid()}"
    fd = db.private_open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, _state_path())


# ---- hooks --------------------------------------------------------------

def handle_claude_hook(payload: dict):
    if not isinstance(payload, dict) or "sessionId" in payload or not payload.get("transcript_path"):
        return  # same guard as the SQLite path: Copilot payloads are dropped
    sid = payload.get("session_id")
    event = payload.get("hook_event_name")
    if not sid:
        return
    if event == "Stop":
        _on_stop(sid, payload["transcript_path"])
        return
    with _locked():
        state = _load_state()
        cur = state["open"].get(sid)
        if event == "UserPromptSubmit":
            if cur:  # superseded before its Stop finished: keep what it used
                _ingest(state, cur, cur["transcript"], sub=False)
                _finish(state, sid, "done" if cur.get("stopped") else "aborted")
            state["open"][sid] = _new_prompt(payload, sid)
        elif event == "StopFailure" and cur:
            _ingest(state, cur, payload["transcript_path"], sub=False)
            _finish(state, sid, "error", error_type(payload.get("error")))
        elif event == "SubagentStop" and cur and payload.get("agent_transcript_path"):
            _ingest(state, cur, payload["agent_transcript_path"], sub=True)
        elif event == "SessionEnd" and cur:
            _ingest(state, cur, cur["transcript"], sub=False)
            _finish(state, sid, "session_ended")
        _save_state(state)


def _on_stop(sid: str, path: str, wait_s: float = 3.0):
    """Finish the open prompt. The transcript can lag the hook by a moment, so retry briefly, but
    sleep without the lock: a new prompt's hook must not wait behind this one."""
    deadline = time.monotonic() + wait_s
    pid = None
    while True:
        with _locked():
            state = _load_state()
            cur = state["open"].get(sid)
            if not cur or (pid and cur["prompt_id"] != pid):
                return  # nothing open, or a newer prompt already finished this one as done
            pid = cur["prompt_id"]
            cur["stopped"] = True
            if _ingest(state, cur, path, sub=False) or time.monotonic() >= deadline:
                _finish(state, sid, "done")
                _save_state(state)
                return
            _save_state(state)
        time.sleep(0.25)


def _new_prompt(p: dict, sid: str) -> dict:
    text = p.get("prompt") if isinstance(p.get("prompt"), str) else None
    repo, branch = git_info(p.get("cwd"))
    return {"prompt_id": p.get("prompt_id") or f"cc:{sid}:{int(time.time() * 1000)}:{os.urandom(4).hex()}",
            "session_id": sid, "started_at": db.now_iso(), "transcript": p["transcript_path"],
            "prompt_preview": preview(text, db.capture_mode()), "prompt_sha256": sha256(text),
            "repo": repo, "git_branch": branch, "username": db.current_user(), "calls": {}, "tools": {}, "route": None}


def _read_new_lines(state: dict, path: str) -> list:
    """Complete lines added since the last read; restarts if the file shrank or was replaced."""
    try:
        st = os.stat(path)
    except OSError:
        return []
    off = state["offsets"].get(path)
    pos = off["offset"] if off and off.get("inode") == st.st_ino and st.st_size >= off["offset"] else 0
    with open(path, "rb") as f:
        f.seek(pos)
        data = f.read()
    end = data.rfind(b"\n")
    if end < 0:
        return []
    state["offsets"][path] = {"offset": pos + end + 1, "inode": st.st_ino}
    return data[:end + 1].decode("utf-8", "replace").splitlines()


def _ingest(state: dict, cur: dict, path: str, sub: bool) -> bool:
    """Add new transcript entries to the open prompt. Returns True if any model call was added."""
    added = False
    periods = settings.off_periods()
    for line in _read_new_lines(state, path):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        ts = db.norm_ts(e.get("timestamp"))
        if not settings.recording_at(ts, periods) or (not sub and ts and ts < cur["started_at"]):
            continue  # off period, or history from before this prompt
        if e.get("type") == "user" and isinstance(e.get("message"), dict):
            for b in e["message"].get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id"):
                    t = cur["tools"].setdefault(str(b["tool_use_id"]), {"name": None, "status": "unknown"})
                    t["status"] = "error" if str(b.get("is_error")).lower() in ("true", "1") else "ok"
            continue
        c = assistant_call(e)
        if c is None:
            continue
        main = not (sub or e.get("isSidechain"))
        cur["calls"][c["key"]] = {"call_key": c["key"], "model": c["model"], "ts": c["ts"],
                                  "is_subagent": int(not main), **{k: c[k] for k in _TOKENS}}
        for tid, name in c["tools"]:
            t = cur["tools"].setdefault(tid, {"name": None, "status": "unknown"})
            t["name"] = name or t["name"]
        if main:
            for text in c["texts"]:
                cur["route"] = parse_route(text) or cur["route"]
        added = True
    return added


def _finish(state: dict, sid: str, status: str, error: str | None = None):
    cur = state["open"].pop(sid)
    calls = sorted(cur["calls"].values(), key=lambda c: (c["ts"] or "", c["call_key"]))
    last = max((c["ts"] for c in calls if c["ts"]), default=None)
    ended = last if last and last >= cur["started_at"] else db.now_iso()
    main_models = [c["model"] for c in calls if not c["is_subagent"]] or [c["model"] for c in calls]
    route = cur["route"] or (None, None, None, None)
    rec = {
        "prompt_id": cur["prompt_id"], "session_id": sid, "client": CLIENT, "status": status, "kind": None,
        "started_at": cur["started_at"], "ended_at": ended, "latency_ms": db.ms_between(cur["started_at"], ended),
        "model": main_models[-1] if main_models else None, "llm_call_count": len(calls),
        "tool_call_count": len(cur["tools"]),
        **{k: sum(c[k] for c in calls) for k in _TOKENS[:4]},
        "ai_units": None,
        "route_strategy": route[0], "route_tier": route[1], "route_effort": route[2], "route_escalated": route[3],
        "feedback_score": None, "feedback_note": None, "error_type": error,
        "prompt_preview": cur["prompt_preview"], "prompt_sha256": cur["prompt_sha256"],
        "repo": cur["repo"], "git_branch": cur["git_branch"], "username": cur.get("username"),
        "calls": calls, "tools": [{"call_key": k, **v} for k, v in cur["tools"].items()],
    }
    fd = db.private_open(records_path(), os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, separators=(",", ":")) + "\n")


# ---- reading ------------------------------------------------------------

def read_records(start: str | None = None, end: str | None = None, path: str | None = None) -> list:
    """Finished prompts in [start, end) by started_at, oldest first. Bad lines are skipped."""
    out = []
    try:
        with open(path or records_path(), encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(r, dict) or not isinstance(r.get("started_at"), str):
                    continue
                if (start and r["started_at"] < start) or (end and r["started_at"] >= end):
                    continue
                out.append(r)
    except FileNotFoundError:
        pass
    out.sort(key=lambda r: r["started_at"])
    return out


def find(ref: str) -> dict:
    """A record by exact id or unique prefix, as `show` resolves it in SQLite."""
    recs = read_records()
    exact = [r for r in recs if r.get("prompt_id") == ref]
    if exact:
        return exact[-1]
    match = {r["prompt_id"]: r for r in recs if str(r.get("prompt_id", "")).startswith(ref)}
    if not match:
        raise ValueError(f"no prompt matches {ref!r}")
    if len(match) > 1:
        raise ValueError(f"{ref!r} matches more than one prompt; give more of the id")
    return next(iter(match.values()))


# ---- move into SQLite ---------------------------------------------------

def import_into(conn, path: str | None = None) -> int:
    """Copy prompts.jsonl into the database once SQLite is available. Returns the number of prompts
    added; prompts already in the database are left unchanged, so it is safe to re-run."""
    n = 0
    old = read_records(path=path)
    for r in old:
        pid, sid = r.get("prompt_id"), r.get("session_id")
        if not pid or not sid:
            continue
        with db.tx(conn):
            db.upsert_session(conn, sid, r.get("client") or CLIENT, r["started_at"], None,
                              r.get("repo"), r.get("git_branch"), r.get("username") or "")
            cur = conn.execute(
                """INSERT INTO prompts (prompt_id, session_id, client, started_at, status,
                                        prompt_preview, prompt_sha256)
                   VALUES (?,?,?,?,?,?,?) ON CONFLICT(prompt_id) DO NOTHING""",
                (pid, sid, r.get("client") or CLIENT, r["started_at"], r.get("status") or "done",
                 r.get("prompt_preview"), r.get("prompt_sha256")))
            if cur.rowcount == 0:  # already in the database: keep its row as it is
                continue
            for c in r.get("calls") or []:
                db.upsert_call(conn, {"call_key": c["call_key"], "prompt_id": pid, "client": r.get("client") or CLIENT,
                                      "model": c.get("model"), "ts": c.get("ts"),
                                      "is_subagent": c.get("is_subagent", 0),
                                      **{k: int(c.get(k) or 0) for k in _TOKENS}})
            for t in r.get("tools") or []:
                conn.execute("INSERT INTO tool_calls (call_key, prompt_id, status, name) VALUES (?,?,?,?) "
                             "ON CONFLICT(call_key) DO NOTHING",
                             (t["call_key"], pid, t.get("status") or "unknown", t.get("name")))
            db.recompute_prompt(conn, pid)
            conn.execute("""UPDATE prompts SET ended_at=?, latency_ms=?, route_strategy=?, route_tier=?,
                              route_effort=?, route_escalated=?, status=?, error_type=?,
                              feedback_score=COALESCE(feedback_score, ?), feedback_note=COALESCE(feedback_note, ?)
                            WHERE prompt_id=?""",
                         (r.get("ended_at"), r.get("latency_ms"), r.get("route_strategy"), r.get("route_tier"),
                          r.get("route_effort"), r.get("route_escalated"), r.get("status") or "done",
                          r.get("error_type"), r.get("feedback_score"),
                          r.get("feedback_note"), pid))
        n += 1
    return n


def export_rows(table="prompts", start=None, end=None, include_preview=False):
    """Same columns as the SQLite export; `calls` has no duration or Copilot fields here."""
    from .manage import EXPORT_CALL_COLS, EXPORT_PROMPT_COLS
    recs = read_records(start, end)
    if table == "prompts":
        cols = list(EXPORT_PROMPT_COLS) + (["prompt_preview"] if include_preview else []) + ["repo", "git_branch", "username"]
        return cols, [[r.get(c) for c in cols] for r in recs]
    if table == "calls":
        cols = list(EXPORT_CALL_COLS)
        rows = []
        for r in recs:
            for c in r.get("calls") or []:
                rows.append([r["prompt_id"], r.get("client")] + [c.get(k) for k in cols[2:]])
        return cols, rows
    raise ValueError(f"unknown table {table!r}")
