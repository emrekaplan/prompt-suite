import json
import os
import re
import time

from . import db, settings
from .redact import preview, sha256

CLIENT = "claude-code"

# Prompt Router's routing line: "↳ <strategy> → <tier> · <model> · <effort> · [STE · ]<reason>".
# Only these structured fields are stored; the reply text itself never is. The model and effort
# come from the router's tiers.json, so any model name and any lower-case effort word is accepted.
ROUTE_RE = re.compile(
    r"^\s*↳\s*(?P<strategy>[\w.-]+)\s*→\s*(?P<tier>[\w.-]+)\s*·\s*[^·\n]+?\s*·\s*"
    r"(?P<effort>[a-z]+)\b[^·\n]*·(?P<rest>[^\n]*)$", re.M)


def parse_route(text):
    """(strategy, tier, effort, escalated) from the last routing line in text, or None."""
    if not isinstance(text, str) or "↳" not in text:
        return None
    m = None
    for m in ROUTE_RE.finditer(text):
        pass
    if m is None:
        return None
    return m["strategy"], m["tier"], m["effort"], int("escalated:" in m["rest"])


def _git_info(cwd):
    """(repo name, branch) from the nearest .git, without spawning git."""
    if not cwd:
        return None, None
    d = os.path.abspath(cwd)
    while True:
        g = os.path.join(d, ".git")
        if os.path.exists(g):
            branch = None
            try:
                if os.path.isfile(g):  # worktree / submodule pointer
                    with open(g, encoding="utf-8") as f:
                        gd = f.read().strip().removeprefix("gitdir:").strip()
                    g = gd if os.path.isabs(gd) else os.path.join(d, gd)
                with open(os.path.join(g, "HEAD"), encoding="utf-8") as f:
                    head = f.read().strip()
                if head.startswith("ref:"):
                    ref = head.removeprefix("ref:").strip()
                    # Keep slashes: refs/heads/feature/x is branch "feature/x".
                    branch = ref.removeprefix("refs/heads/") if ref.startswith("refs/heads/") \
                        else ref.rsplit("/", 1)[-1]
            except OSError:
                pass
            return os.path.basename(d), branch
        parent = os.path.dirname(d)
        if parent == d:
            return os.path.basename(os.path.abspath(cwd)), None
        d = parent


def git_info(cwd):
    return _git_info(cwd)


def prompt_for_ts(conn, session_id, ts):
    """Latest prompt of the session that started at or before ts (fallback: earliest)."""
    row = conn.execute(
        "SELECT prompt_id FROM prompts WHERE session_id=? AND client=? AND started_at<=? "
        "ORDER BY started_at DESC, rowid DESC LIMIT 1", (session_id, CLIENT, ts or db.now_iso())).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT prompt_id FROM prompts WHERE session_id=? AND client=? ORDER BY started_at, rowid LIMIT 1",
            (session_id, CLIENT)).fetchone()
    return row[0] if row else None


def assistant_call(e: dict):
    """Usage of one assistant transcript entry, or None. Pure: no database, so the SQLite-free
    store can use it too. Streamed copies of a message share `key`; the last copy wins."""
    msg = e.get("message")
    if e.get("type") != "assistant" or not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
        return None
    model = msg.get("model")
    if model == "<synthetic>":
        return None
    mid = msg.get("id") or e.get("uuid")
    if not mid:
        return None
    key = f"{mid}:{e['requestId']}" if e.get("requestId") else mid
    u = msg["usage"]
    cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
    cw1h = int(cc.get("ephemeral_1h_input_tokens") or 0)
    cw = int(u.get("cache_creation_input_tokens") or 0) or (
        cw1h + int(cc.get("ephemeral_5m_input_tokens") or 0))
    tools, texts = [], []
    for i, b in enumerate(msg.get("content") or []):
        if isinstance(b, dict) and b.get("type") == "tool_use":
            tools.append((b.get("id") or f"{key}#{i}",
                          b["name"][:200] if isinstance(b.get("name"), str) else None))
        elif isinstance(b, dict) and b.get("type") == "text":
            texts.append(b.get("text"))
    return {"key": key, "model": model, "ts": db.norm_ts(e.get("timestamp")),
            "input_tokens": int(u.get("input_tokens") or 0), "output_tokens": int(u.get("output_tokens") or 0),
            "cache_read_tokens": int(u.get("cache_read_input_tokens") or 0),
            "cache_write_tokens": cw, "cache_write_1h_tokens": min(cw1h, cw), "tools": tools, "texts": texts}


def _parse_batch(conn, lines, forced_prompt, forced_session, forced_sub):
    calls: dict[str, dict] = {}
    tool_results: dict[str, tuple[str, str]] = {}
    tool_names: dict[str, str] = {}
    routes: dict[str, tuple] = {}
    periods = settings.off_periods()
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            db.log_error("claude transcript: bad JSON line skipped")
            continue
        if not isinstance(e, dict):
            continue
        msg = e.get("message")
        if not isinstance(msg, dict):
            continue
        if e.get("type") == "user":
            ts = db.norm_ts(e.get("timestamp"))
            if not settings.recording_at(ts, periods):
                continue
            pid = (forced_prompt if forced_sub else None) or prompt_for_ts(
                conn, forced_session or e.get("sessionId"), ts) or forced_prompt
            if pid:
                for block in msg.get("content") or []:
                    if not isinstance(block, dict) or block.get("type") != "tool_result":
                        continue
                    tool_id = block.get("tool_use_id")
                    if tool_id:
                        failed = str(block.get("is_error")).lower() in ("true", "1")
                        tool_results[str(tool_id)] = (pid, "error" if failed else "ok", ts)
            continue
        c = assistant_call(e)
        if c is None or not settings.recording_at(c["ts"], periods):
            continue
        pid = (forced_prompt if forced_sub else None) or prompt_for_ts(
            conn, forced_session or e.get("sessionId"), c["ts"]) or forced_prompt
        if not pid:
            continue
        tool_ids = []
        main_thread = not (forced_sub or e.get("isSidechain"))
        for tid, name in c["tools"]:
            tool_ids.append(tid)
            if name:
                tool_names[tid] = name
        if main_thread:
            for text in c["texts"]:
                route = parse_route(text)
                if route:
                    routes[pid] = route
        key = c["key"]
        prev = calls.get(key)
        calls[key] = {  # last copy wins: streamed chunks repeat the usage
            "call_key": key, "prompt_id": pid, "client": CLIENT, "model": c["model"], "ts": c["ts"],
            "is_subagent": int(bool(forced_sub or e.get("isSidechain"))),
            "input_tokens": c["input_tokens"], "output_tokens": c["output_tokens"],
            "cache_read_tokens": c["cache_read_tokens"], "cache_write_tokens": c["cache_write_tokens"],
            "cache_write_1h_tokens": c["cache_write_1h_tokens"],
            "status": "ok",
            "_tools": (prev["_tools"] if prev else []) + tool_ids,
        }
    touched = set()
    for key, d in calls.items():
        tool_ids = list(dict.fromkeys(d.pop("_tools")))
        d["tool_uses"] = len(tool_ids)
        old = conn.execute("SELECT tool_uses FROM llm_calls WHERE call_key=?", (key,)).fetchone()
        if old:
            # Streamed blocks of one message can span batches: add only tool ids not seen before.
            seen = {r[0] for r in conn.execute(
                f"SELECT call_key FROM tool_calls WHERE call_key IN ({','.join('?' * len(tool_ids))})",
                tool_ids)} if tool_ids else set()
            d["tool_uses"] = old[0] + sum(1 for t in tool_ids if t not in seen)
        db.upsert_call(conn, d)
        for t in tool_ids:
            conn.execute(
                "INSERT INTO tool_calls (call_key, prompt_id, name, ts) VALUES (?,?,?,?) "
                "ON CONFLICT(call_key) DO UPDATE SET prompt_id=excluded.prompt_id, "
                "name=COALESCE(excluded.name, tool_calls.name), ts=COALESCE(excluded.ts, tool_calls.ts)",
                (t, d["prompt_id"], tool_names.get(t), d["ts"]))
        touched.add(d["prompt_id"])
    for tool_id, (pid, status, result_ts) in tool_results.items():
        ended = conn.execute("SELECT ts FROM tool_calls WHERE call_key=?", (tool_id,)).fetchone()
        started = ended[0] if ended else None
        conn.execute(
            "INSERT INTO tool_calls (call_key, prompt_id, status, ended_at, duration_ms) VALUES (?,?,?,?,?) "
            "ON CONFLICT(call_key) DO UPDATE SET prompt_id=excluded.prompt_id, status=excluded.status, "
            "ended_at=COALESCE(excluded.ended_at, tool_calls.ended_at), "
            "duration_ms=COALESCE(excluded.duration_ms, tool_calls.duration_ms)",
            (tool_id, pid, status, result_ts,
             db.ms_between(started, result_ts) if started and result_ts else None),
        )
        touched.add(pid)
    for pid, (strategy, tier, effort, escalated) in routes.items():
        conn.execute("UPDATE prompts SET route_strategy=?, route_tier=?, route_effort=?, route_escalated=? "
                     "WHERE prompt_id=?", (strategy, tier, effort, escalated, pid))
        touched.add(pid)
    for pid in touched:
        db.recompute_prompt(conn, pid)
    return touched


def ingest_transcript(conn, path, forced_prompt=None, forced_session=None, forced_sub=False,
                      retry_s=0.0):
    """Parse new transcript bytes. Retries briefly while the transcript lags the hook."""
    deadline = time.monotonic() + retry_s
    touched: set = set()

    def handler(lines):
        touched.update(_parse_batch(conn, lines, forced_prompt, forced_session, forced_sub))

    while True:
        if os.path.exists(path):
            db.ingest_file(conn, path, "claude_transcript", handler)
        if touched or time.monotonic() >= deadline:
            return touched
        time.sleep(0.25)


def finalize(conn, prompt_id, close=True, completed=False):
    """Recompute totals and timing. `completed` means a Stop hook confirmed this turn finished
    (Stop does not fire on a user interrupt), so it overrides an `aborted` set by a racing prompt."""
    with db.tx(conn):
        row = conn.execute("SELECT started_at, status, ended_at FROM prompts WHERE prompt_id=?",
                           (prompt_id,)).fetchone()
        if not row:
            return
        last = conn.execute("SELECT MAX(ts) FROM llm_calls WHERE prompt_id=?", (prompt_id,)).fetchone()[0]
        if last and last >= row[0]:
            ended = last
        elif close:
            ended = db.now_iso()
        else:  # no model call and nothing closing it (e.g. `rescan`): "now" would invent a huge latency
            ended = row[2]
        db.recompute_prompt(conn, prompt_id)
        closable = ("open", "done", "session_ended") + (("aborted",) if completed else ())
        status = "done" if (close and row[1] in closable) else row[1]
        conn.execute("UPDATE prompts SET ended_at=?, latency_ms=?, status=? WHERE prompt_id=?",
                     (ended, db.ms_between(row[0], ended), status, prompt_id))


def _current_prompt(conn, session_id, before=None):
    """Latest prompt of the session, ignoring prompts submitted after `before` (ISO time)."""
    row = conn.execute("SELECT prompt_id FROM prompts WHERE session_id=? AND client=? AND started_at<=? "
                       "ORDER BY started_at DESC, rowid DESC LIMIT 1",
                       (session_id, CLIENT, before or db.now_iso())).fetchone()
    return row[0] if row else None


def handle_hook(payload: dict):
    if not isinstance(payload, dict):
        return
    # Copilot CLI also fires Claude-style hooks configured in a repo: drop its payloads.
    if "sessionId" in payload or not payload.get("transcript_path"):
        return
    received = db.now_iso()  # before any DB wait: an async Stop must not pick a newer prompt
    event = payload.get("hook_event_name")
    sid = payload.get("session_id")
    if not sid:
        return
    conn = db.connect()
    try:
        if event == "UserPromptSubmit":
            _on_prompt(conn, payload, sid)
        elif event == "Stop":
            _on_stop(conn, payload, sid, payload["transcript_path"], False, received)
        elif event == "StopFailure":
            _on_stop(conn, payload, sid, payload["transcript_path"], False, received,
                     failure=error_type(payload.get("error")))
        elif event == "SubagentStop":
            _on_stop(conn, payload, sid, payload.get("agent_transcript_path"), True, received)
        elif event == "SessionEnd":
            with db.tx(conn):
                conn.execute("UPDATE sessions SET ended_at=?, end_reason=? WHERE session_id=?",
                             (db.now_iso(), payload.get("reason"), sid))
                # An async Stop may still be importing this turn, so use a status finalize() can finish.
                conn.execute("UPDATE prompts SET status='session_ended' WHERE session_id=? AND client=? "
                             "AND status='open'", (sid, CLIENT))
    finally:
        conn.close()


def _on_prompt(conn, p, sid):
    now = db.now_iso()
    cwd = p.get("cwd")
    repo, branch = git_info(cwd)
    text = p.get("prompt") if isinstance(p.get("prompt"), str) else None
    # Random suffix: two prompts in the same millisecond must not share (and overwrite) one row.
    pid = p.get("prompt_id") or f"cc:{sid}:{int(time.time() * 1000)}:{os.urandom(4).hex()}"
    with db.tx(conn):
        db.upsert_session(conn, sid, CLIENT, now, cwd, repo, branch)
        conn.execute("UPDATE prompts SET status='aborted' WHERE session_id=? AND client=? "
                     "AND status='open' AND prompt_id<>?", (sid, CLIENT, pid))
        conn.execute(
            """INSERT INTO prompts (prompt_id, session_id, client, prompt_preview, prompt_sha256,
                                    started_at, status)
               VALUES (?,?,?,?,?,?,'open')
               ON CONFLICT(prompt_id) DO UPDATE SET
                 prompt_preview=excluded.prompt_preview, prompt_sha256=excluded.prompt_sha256""",
            (pid, sid, CLIENT, preview(text, db.capture_mode()), sha256(text), now))


# StopFailure `error` values documented for Claude Code hooks; anything else is stored as "unknown".
ERROR_TYPES = ("rate_limit", "authentication_failed", "oauth_org_not_allowed", "account_on_hold", "billing_error",
               "invalid_request", "model_not_found", "server_error", "max_output_tokens", "cloud_credential_error",
               "unknown")


def error_type(value) -> str:
    """Only the documented error type is stored, never error_details or the error message text."""
    return value if value in ERROR_TYPES else "unknown"


def _on_stop(conn, p, sid, path, sub, received=None, failure=None):
    if not path:
        return
    pid = p.get("prompt_id")
    if not pid or not conn.execute("SELECT 1 FROM prompts WHERE prompt_id=?", (pid,)).fetchone():
        pid = _current_prompt(conn, sid, received)
    if not pid:
        return
    touched = ingest_transcript(conn, path, forced_prompt=pid, forced_session=sid, forced_sub=sub,
                                retry_s=0.0 if sub else 3.0)
    for t in touched | {pid}:
        finalize(conn, t, close=not sub and t == pid, completed=not sub and t == pid)
    if failure:  # StopFailure replaces Stop: the turn ended on an API error
        conn.execute("UPDATE prompts SET status='error', error_type=? WHERE prompt_id=?", (failure, pid))
