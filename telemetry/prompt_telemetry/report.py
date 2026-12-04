import json
import os
import time

from . import copilot, db, insights

NOTE = "USD is API-equivalent (an estimate, not your bill). Copilot cost is shown in AI units first."


def _table(headers, rows):
    rows = [["" if v is None else str(v) for v in r] for r in rows]
    widths = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)]
    lines = ["  ".join(h.ljust(w) for h, w in zip(headers, widths))]
    lines += ["  ".join(v.ljust(w) for v, w in zip(r, widths)) for r in rows]
    return "\n".join(lines)


def sync(conn):
    try:
        copilot.import_all(conn, retention=True)
    except Exception as e:
        db.log_error(f"import before report: {e!r}")


GROUPS = {
    "day": ("date(p.started_at,'localtime')", ""),
    "repo": ("COALESCE(s.repo,'(unknown)')", "LEFT JOIN sessions s ON s.session_id=p.session_id"),
    "model": ("COALESCE(p.model,'(none)')", ""),
    "client": ("p.client", ""),
    "tier": ("COALESCE(p.route_strategy || ' -> ' || p.route_tier, '(unrouted)')", ""),
    "session": ("p.session_id || ' (' || COALESCE(s.repo,'-') || ')'",
                "LEFT JOIN sessions s ON s.session_id=p.session_id"),
}
# Sessions sort by when they started, newest first; the other groupings sort by key.
_ORDER = {"session": "MIN(p.started_at) DESC"}


def _where(start, end, col="p.started_at"):
    sql, params = "p.prompt_id NOT LIKE 'cph:%'", []
    if start:
        sql += f" AND {col}>=?"
        params.append(start)
    if end:
        sql += f" AND {col}<?"
        params.append(end)
    return sql, params


def stats(conn, days=7, by="day", since=None, until=None):
    sync(conn)
    expr, join = GROUPS[by]
    where, params = _where(*db.window(days, since, until))
    rows = conn.execute(
        f"""SELECT {expr} AS g, COUNT(*), ROUND(SUM(p.cost_usd),2), ROUND(SUM(p.ai_units),2),
                   SUM(p.input_tokens+p.output_tokens+p.cache_read_tokens+p.cache_write_tokens),
                   ROUND(AVG(p.latency_ms)/1000.0,1), SUM(p.cost_incomplete)
            FROM prompts p {join} WHERE {where}
            GROUP BY g ORDER BY {_ORDER.get(by, "g DESC")}""", params).fetchall()
    print(_table([by, "prompts", "usd_api_equiv", "ai_units", "tokens", "avg_s", "unpriced"], rows))
    print(f"\n{NOTE}")


def tool_rows(conn, days=7, since=None, until=None, limit=30):
    """Per tool name: calls, failures, failure rate, prompts. Names are recorded from 1.4.0 on."""
    where, params = _where(*db.window(days, since, until))
    return conn.execute(
        f"""SELECT COALESCE(t.name, '(unnamed)') AS tool, p.client, COUNT(*) AS calls,
                   SUM(t.status='error') AS failed, SUM(t.status='unknown') AS unknown,
                   ROUND(100.0*SUM(t.status='error')/NULLIF(SUM(t.status!='unknown'),0),1) AS fail_pct,
                   COUNT(DISTINCT t.prompt_id) AS prompts
            FROM tool_calls t JOIN prompts p ON p.prompt_id=t.prompt_id WHERE {where}
            GROUP BY tool, p.client ORDER BY calls DESC, tool LIMIT ?""", params + [limit]).fetchall()


def tools(conn, days=7, since=None, until=None, limit=30, as_json=False):
    sync(conn)
    cols = ["tool", "client", "calls", "failed", "unknown", "fail_pct", "prompts"]
    rows = tool_rows(conn, days, since, until, limit)
    if as_json:
        print(json.dumps([dict(zip(cols, r)) for r in rows], indent=2))
        return
    print(_table(cols, rows))
    print("\nfail_pct leaves out calls whose outcome was not recorded. Tools recorded before 1.4.0 "
          "show as (unnamed); `rescan --all` names them where the transcripts still exist.")


def prices(conn, model=None):
    from .prices import lookup, override_path
    if model:
        r = lookup(conn, model, db.now_iso())
        print(f"{model}: " + ("no price (calls are flagged unpriced)" if r is None else
                              f"row {r[1]} from {r[2]}: in {r[4]}, out {r[5]}, cache write 5m {r[6]} / "
                              f"1h {r[7]}, cache read {r[8]} USD per 1M tokens"))
        return
    rows = conn.execute("""SELECT model_prefix, effective_from, min_prompt_tokens, in_per_m, out_per_m,
                                  cache_write_5m_per_m, cache_write_1h_per_m, cache_read_per_m
                           FROM prices ORDER BY model_prefix, effective_from, min_prompt_tokens""").fetchall()
    print(_table(["prefix", "from", "min_prompt", "in", "out", "cw_5m", "cw_1h", "cache_rd"], rows))
    path = override_path()
    print(f"\nUSD per 1M tokens. Overrides: {path}" + ("" if os.path.exists(path) else " (none)"))


def tail(conn, n=20):
    sync(conn)
    rows = conn.execute(
        """SELECT p.prompt_id, p.started_at, p.client, p.status, p.model, p.latency_ms,
                  p.llm_call_count, p.tool_call_count, p.cost_usd, p.ai_units, p.prompt_preview
           FROM prompts p WHERE p.prompt_id NOT LIKE 'cph:%'
           ORDER BY p.started_at DESC LIMIT ?""", (n,)).fetchall()
    print_tail([dict(zip(TAIL_KEYS, r)) for r in rows])


TAIL_KEYS = ("prompt_id", "started_at", "client", "status", "model", "latency_ms", "llm_call_count",
             "tool_call_count", "cost_usd", "ai_units", "prompt_preview")


def print_tail(prompts):
    """Newest first. The id column is a prefix that `show` and `feedback` accept."""
    rows = [[(p["prompt_id"] or "")[:20], (p["started_at"] or "")[:19], p["client"], p["status"], p["model"],
             None if p["latency_ms"] is None else f"{p['latency_ms'] / 1000:.1f}", p["llm_call_count"],
             p["tool_call_count"], None if p["cost_usd"] is None else f"{p['cost_usd']:.4f}",
             None if p["ai_units"] is None else f"{p['ai_units']:.2f}", (p["prompt_preview"] or "")[:50] or None]
            for p in prompts]
    print(_table(["id", "started_utc", "client", "status", "model", "secs", "llm", "tools", "usd_est", "aiu",
                  "preview"], rows))
    print(f"\n{NOTE}")


def _usd(v):
    return None if v is None else f"{v:.4f}"


def waste(conn, days=7, limit=20, as_json=False):
    sync(conn)
    data = insights.find_waste(conn, days, limit)
    if as_json:
        print(json.dumps(data, indent=2))
        return data
    share = f" ({100 * data['estimated_waste_usd'] / data['total_cost_usd']:.1f}% of spend)" \
        if data["total_cost_usd"] else ""
    print(f"Last {days} days: {data['flagged_prompts']} flagged prompts, estimated avoidable cache "
          f"cost ${data['estimated_waste_usd']:.4f} of ${data['total_cost_usd']:.4f}{share}; "
          f"{data['sessions_with_repeated_rebuilds']} sessions rebuilt the cache more than once.\n")
    rows = [[f["started_at"][:19], f["client"], f["repo"], f["model"], ",".join(f["signals"]),
             f["rebuilds"], f["rebuilds_while_cache_live"], f["rebuilt_tokens"],
             f"{f['longest_gap_s']:.0f}", _usd(f["est_waste_usd"]), _usd(f["cost_usd"]), f["prompt_id"]]
            for f in data["findings"]]
    print(_table(["started_utc", "client", "repo", "model", "signals", "rebuilds", "while_live",
                  "rebuilt_tok", "max_gap_s", "est_waste_usd", "cost_usd", "prompt_id"], rows))
    print("\nest_waste_usd = cache-write premium over a cache hit for the rebuilt tokens (an estimate). "
          f"Rebuilds after an idle gap over {insights.CACHE_TTL_S}s ({insights.CACHE_TTL_1H_S}s for sessions "
          "using the 1-hour cache) are often unavoidable; "
          "'while_live' rebuilds happened inside the cache lifetime and are worth investigating.")
    return data


def alerts(conn, days=1, baseline_days=30, factor=3.0, as_json=False):
    sync(conn)
    data = insights.find_anomalies(conn, days, baseline_days, factor)
    if as_json:
        print(json.dumps(data, indent=2))
        return data
    if data["alerts"]:
        rows = [[a["started_at"][:19], a["client"], a["repo"], a["model"], a["metric"],
                 a["value"], a["baseline_p95"], "inf" if a["ratio"] is None else f"{a['ratio']}x",
                 a["prompt_id"]] for a in data["alerts"]]
        print(_table(["started_utc", "client", "repo", "model", "metric", "value", "p95", "ratio",
                      "prompt_id"], rows))
    else:
        print(f"No anomalies in the last {days} days (threshold {factor}x the {baseline_days}-day p95).")
    if data["insufficient_baseline"]:
        print(f"\nSkipped (fewer than {data['min_baseline_samples']} baseline prompts): "
              + ", ".join(data["insufficient_baseline"]))
    return data


def routing(conn, days=7, baseline=None, as_json=False):
    sync(conn)
    data = insights.routing_savings(conn, days, baseline)
    if as_json:
        print(json.dumps(data, indent=2))
        return data
    rows = [[g["strategy"], g["tier"], g["prompts"], g["escalated"], _usd(g["cost_usd"]),
             _usd(g["baseline_usd"]), "" if g["saved_pct"] is None else f"{g['saved_pct']}%", g["unpriced_calls"]]
            for g in data["groups"] + [data["total"]]]
    print(_table(["strategy", "tier", "prompts", "escalated", "usd_actual", "usd_baseline", "saved",
                  "unpriced_calls"], rows))
    print(f"\nBaseline: the same calls' tokens priced as {baseline} (an estimate; another model would not use "
          f"exactly the same tokens). {data['unrouted_claude_prompts']} Claude Code prompts in the window had "
          "no Prompt Router routing line.")
    return data


def model_fit(conn, days=30, max_output=insights.FIT_MAX_OUTPUT, max_tools=insights.FIT_MAX_TOOLS, targets=None,
              as_json=False):
    sync(conn)
    data = insights.model_fit(conn, days, max_output, max_tools, targets)
    if as_json:
        print(json.dumps(data, indent=2))
        return data
    rows = []
    for g in data["groups"]:
        for t, a in g["alternatives"].items():
            if a["prompts"]:
                rows.append([g["model"], g["prompts"], g["small_prompts"], t, a["prompts"], _usd(a["actual_usd"]),
                             _usd(a["cost_usd"]), f"{a['saved_pct']}%"])
    if not rows:
        print(f"No small turns on a pricier model in the last {days} days (targets: {', '.join(data['targets'])}).")
        return data
    print(_table(["model", "turns", "small", "target", "small_on_target", "usd_actual", "usd_target", "saved"], rows))
    print(f"\nSmall turn: at most {max_output} output tokens and {max_tools} tool calls, finished normally. "
          + data["note"])
    return data


def pr_summary(conn, repo, branch, days=None, fmt="md"):
    sync(conn)
    data = insights.pr_usage(conn, repo, branch, days)
    if fmt == "json":
        print(json.dumps(data, indent=2))
    elif fmt == "trailer":
        print(insights.pr_trailer(data))
    else:
        print(insights.pr_markdown(data), end="")
    return data


def dashboard(conn, days=7, output=None):
    from .dashboard import write
    sync(conn)
    return write(conn, days, output)


def rescan(conn):
    from . import claude
    with db.tx(conn):
        conn.execute("UPDATE file_offsets SET byte_offset=0, inode=NULL, size=NULL")
    paths = conn.execute("SELECT path, kind FROM file_offsets").fetchall()
    for path, kind in paths:
        if not os.path.exists(path):
            continue
        if kind == "claude_transcript":
            claude.ingest_transcript(conn, path)
        elif kind == "copilot_otel":
            copilot.import_file(conn, path)
    with db.tx(conn):
        db.reprice_all(conn)
        copilot.join_pending(conn)
        for (pid,) in conn.execute("SELECT prompt_id FROM prompts").fetchall():
            db.recompute_prompt(conn, pid)
    for (pid,) in conn.execute("SELECT prompt_id FROM prompts WHERE client='claude-code'").fetchall():
        claude.finalize(conn, pid, close=False)


def doctor(conn_factory):
    ok = lambda b: "ok  " if b else "WARN"  # noqa: E731
    from . import settings
    print(f"prompt_telemetry home: {db.home()}")
    print(f"{ok(settings.enabled())} recording "
          + ("on" if settings.enabled() else "off (turn on: prompt_telemetry on)"))
    path = db.db_path()
    if settings.store() == "jsonl":
        from .jsonl_store import records_path
        hint = "" if settings.sqlite_available() else (
            ": this Python has no sqlite3 module; install a Python built with SQLite, "
            "then run `prompt_telemetry import jsonl`")
        print(f"WARN storage: JSONL fallback {records_path()} (Claude Code only){hint}")
        return
    print("ok   storage: SQLite")
    from .jsonl_store import records_path
    if os.path.exists(records_path()):
        print(f"WARN {records_path()} exists: move it into SQLite with `prompt_telemetry import jsonl`")
    if not os.path.exists(path):
        print("WARN db missing: run `prompt_telemetry init`")
        return
    for p in (path, path + "-wal", path + "-shm"):
        if os.path.exists(p):
            mode = os.stat(p).st_mode & 0o777
            print(f"{ok(mode & 0o077 == 0)} {os.path.basename(p)} mode {mode:o}")
    from . import install
    for label, path, missing_fn, optional in (
            ("Claude hooks", install.claude_settings_path(), install.claude_missing_events, ""),
            ("Copilot CLI hooks", install.copilot_hooks_path(), install.copilot_missing_events, " (optional)")):
        try:
            missing = missing_fn(install._read_json(path))
        except install.ApplyError as e:
            print(f"WARN {label}{optional}: {e}")
            continue
        detail = "all events" if not missing else "missing " + ", ".join(missing)
        hint = "" if not missing else " (fix: prompt_telemetry init --apply)"
        print(f"{ok(not missing)} {label}{optional} in {path}: {detail}{hint}")
    env = os.environ.get("COPILOT_OTEL_FILE_EXPORTER_PATH")
    print(f"{ok(bool(env))} COPILOT_OTEL_FILE_EXPORTER_PATH = {env or '(unset)'}")
    files = copilot.default_files()
    if not files:
        print("WARN no Copilot OTel files found (exporter off?)")
    for f in files:
        age = time.time() - os.stat(f).st_mtime
        print(f"ok   {f}: {os.stat(f).st_size} bytes, last write {int(age)}s ago")
    conn = conn_factory()
    try:
        aborted = conn.execute("SELECT COUNT(*) FROM prompts WHERE prompt_id LIKE 'cph:%' "
                               "AND status='aborted'").fetchone()[0]
        if aborted:
            print(f"WARN {aborted} Copilot hook prompts never matched an OTel trace (exporter off?)")
        unpriced = conn.execute("SELECT model, COUNT(*) FROM llm_calls WHERE cost_usd IS NULL "
                                "GROUP BY model").fetchall()
        for m, n in unpriced:
            print(f"WARN unpriced model {m!r}: {n} calls")
        if not unpriced:
            print("ok   all models priced")
        from . import budget
        rows, problems = budget.status(conn, os.getcwd())
        for msg in problems:
            print(f"WARN budget: {msg}")
        for r in rows:
            if r["state"] != "ok":
                print(f"WARN budget {r['scope']} {budget.PERIOD_LABELS[r['period']]}: ${r['spent']:.2f} of "
                      f"${r['limit']:g} ({r['pct']}%)")
        if rows and not any(r["state"] != "ok" for r in rows):
            print(f"ok   {len(rows)} budgets within limits")
    finally:
        conn.close()
    try:
        with open(db.error_log_path(), encoding="utf-8") as f:
            last = f.readlines()[-1:]
        print(f"last error: {last[0].strip()}" if last else "ok   no errors logged")
    except OSError:
        print("ok   no errors logged")
