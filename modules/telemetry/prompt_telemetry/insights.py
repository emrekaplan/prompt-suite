"""Derived signals over local telemetry: avoidable cache rebuilds, token/tool-count outliers, routing
and per-branch usage.

Everything here is computed from token counts and timestamps already in the database; nothing new is
stored, no prompt text is read, and no money is estimated.
"""
import math

from . import db
from .budget import tokens

# ---- waste detector -----------------------------------------------------

REBUILD_MIN_TOKENS = 20_000      # smaller cache writes are normal turn-to-turn growth
REBUILD_MAX_READ_SHARE = 0.2     # cache_read / (cache_read + cache_write) below this = cold cache
CACHE_TTL_S = 300                # default prompt-cache lifetime; longer gaps explain a rebuild
CACHE_TTL_1H_S = 3600            # lifetime for sessions that write to the 1-hour cache
WRITE_HEAVY_MIN_TOKENS = 50_000
WRITE_HEAVY_MIN_CALLS = 3

_REBUILD_SQL = """
WITH c AS (
  SELECT l.prompt_id, l.call_key, l.ts, p.session_id,
         l.cache_read_tokens AS cr, l.cache_write_tokens AS cw,
         l.cache_write_1h_tokens AS cw1h,
         LAG(l.ts) OVER (PARTITION BY p.session_id ORDER BY l.ts, l.call_key) AS prev_ts
  FROM llm_calls l JOIN prompts p ON p.prompt_id = l.prompt_id
  WHERE l.is_subagent = 0 AND l.ts IS NOT NULL AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')
    AND p.session_id IN (SELECT session_id FROM prompts WHERE started_at >= ?)
)
SELECT c.prompt_id, c.session_id, c.ts, c.prev_ts, c.cr, c.cw
FROM c JOIN prompts p ON p.prompt_id = c.prompt_id
WHERE p.started_at >= ? AND c.prev_ts IS NOT NULL AND c.cw >= ?
ORDER BY c.ts
"""

_HOUR_CACHE_SESSIONS_SQL = """
SELECT DISTINCT p.session_id FROM llm_calls l JOIN prompts p ON p.prompt_id = l.prompt_id
WHERE l.cache_write_1h_tokens > 0 AND p.session_id IN (SELECT session_id FROM prompts WHERE started_at >= ?)
"""

_PROMPT_SQL = """
SELECT p.prompt_id, p.started_at, p.client, COALESCE(s.repo, '(unknown)'), COALESCE(p.model, '(none)'),
       p.input_tokens + p.output_tokens + p.cache_read_tokens + p.cache_write_tokens,
       p.cache_read_tokens, p.cache_write_tokens, p.llm_call_count
FROM prompts p LEFT JOIN sessions s ON s.session_id = p.session_id
WHERE p.started_at >= ? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')
"""


def _since(days):
    return db.add_seconds(db.now_iso(), -days * 86400)


def find_waste(conn, days=7, limit=20, min_rebuild_tokens=REBUILD_MIN_TOKENS):
    """Find prompts whose cache was rebuilt from scratch, or where caching is not paying off.

    A *rebuild* is a main-thread call that is not the session's first call, writes a large cache
    block and reads almost none of it back. Its rebuilt tokens would have been cache reads on a warm
    cache. Idle gaps longer than the cache lifetime explain a rebuild and are often unavoidable;
    rebuilds inside the lifetime point at something invalidating the cache.
    """
    since = _since(days)
    findings: dict[str, dict] = {}
    per_session: dict[str, int] = {}
    # A session that writes 1-hour cache entries keeps its cache for an hour, not 5 minutes.
    hour_cache = {r[0] for r in conn.execute(_HOUR_CACHE_SESSIONS_SQL, (since,))}
    for pid, sid, ts, prev_ts, cr, cw in conn.execute(_REBUILD_SQL, (since, since, min_rebuild_tokens)):
        if cr / (cr + cw) >= REBUILD_MAX_READ_SHARE:
            continue
        gap_s = (db.ms_between(prev_ts, ts) or 0) / 1000
        live = gap_s <= (CACHE_TTL_1H_S if sid in hour_cache else CACHE_TTL_S)
        f = findings.setdefault(pid, {"rebuilds": 0, "rebuilt_tokens": 0, "live_tokens": 0,
                                      "longest_gap_s": 0.0, "idle_gap_rebuilds": 0})
        f["rebuilds"] += 1
        f["rebuilt_tokens"] += cw
        f["live_tokens"] += cw if live else 0
        f["longest_gap_s"] = max(f["longest_gap_s"], gap_s)
        f["idle_gap_rebuilds"] += not live
        per_session[sid] = per_session.get(sid, 0) + 1

    total_tokens = 0
    rows = []
    for pid, started, client, repo, model, prompt_tokens, cr, cw, calls in conn.execute(_PROMPT_SQL, (since,)):
        total_tokens += prompt_tokens
        signals = []
        f = findings.get(pid)
        if f:
            signals.append("cache_rebuild")
        if cw >= WRITE_HEAVY_MIN_TOKENS and cw > cr and calls >= WRITE_HEAVY_MIN_CALLS:
            signals.append("write_heavy")
        if not signals:
            continue
        f = f or {"rebuilds": 0, "rebuilt_tokens": 0, "live_tokens": 0, "longest_gap_s": 0.0,
                  "idle_gap_rebuilds": 0}
        rows.append({
            "prompt_id": pid, "started_at": started, "client": client, "repo": repo, "model": model,
            "signals": signals, "rebuilds": f["rebuilds"], "rebuilt_tokens": f["rebuilt_tokens"],
            "rebuilt_while_cache_live_tokens": f["live_tokens"],
            "longest_gap_s": round(f["longest_gap_s"], 1),
            "rebuilds_after_idle": f["idle_gap_rebuilds"],
            "rebuilds_while_cache_live": f["rebuilds"] - f["idle_gap_rebuilds"],
            "total_tokens": prompt_tokens, "cache_read_tokens": cr, "cache_write_tokens": cw,
        })
    rows.sort(key=lambda r: (-r["rebuilt_while_cache_live_tokens"], -r["rebuilt_tokens"], r["started_at"]))
    return {
        "window_days": days,
        "total_tokens": total_tokens,
        "rebuilt_tokens": sum(r["rebuilt_tokens"] for r in rows),
        "rebuilt_while_cache_live_tokens": sum(r["rebuilt_while_cache_live_tokens"] for r in rows),
        "flagged_prompts": len(rows),
        "sessions_with_repeated_rebuilds": sum(1 for n in per_session.values() if n >= 2),
        "findings": rows[:limit],
    }


# ---- anomaly alerts -----------------------------------------------------

MIN_BASELINE_SAMPLES = 20
# (metric column, absolute floor): a ratio alone is noise when the baseline is tiny.
ANOMALY_METRICS = (("total_tokens", 1_000_000), ("tool_call_count", 25), ("llm_call_count", 25))

_ANOMALY_SQL = """
SELECT p.prompt_id, p.started_at, p.client, COALESCE(s.repo, '(unknown)'), COALESCE(p.model, '(none)'),
       p.input_tokens + p.output_tokens + p.cache_read_tokens + p.cache_write_tokens,
       p.tool_call_count, p.llm_call_count
FROM prompts p LEFT JOIN sessions s ON s.session_id = p.session_id
WHERE p.started_at >= ? AND p.started_at < ? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')
"""


def percentile(values, q):
    """Nearest-rank percentile, matching the dashboard."""
    if not values:
        return None
    values = sorted(values)
    return values[max(0, math.ceil(q * len(values)) - 1)]


def find_anomalies(conn, days=1, baseline_days=30, factor=3.0):
    """Flag recent prompts far above the user's own history.

    The baseline is the p95 of each metric per client over the `baseline_days` before the window
    (the window itself is excluded so outliers cannot hide in their own baseline). A prompt is
    flagged when it exceeds factor x p95 and an absolute floor.
    """
    now = db.now_iso()
    start = db.add_seconds(now, -days * 86400)
    baseline_start = db.add_seconds(start, -baseline_days * 86400)
    names = [m for m, _ in ANOMALY_METRICS]
    idx = {"total_tokens": 5, "tool_call_count": 6, "llm_call_count": 7}

    samples: dict[tuple[str, str], list] = {}
    for row in conn.execute(_ANOMALY_SQL, (baseline_start, start)):
        for m in names:
            if row[idx[m]] is not None:
                samples.setdefault((row[2], m), []).append(row[idx[m]])
    p95 = {k: percentile(v, 0.95) for k, v in samples.items() if len(v) >= MIN_BASELINE_SAMPLES}

    alerts, skipped = [], set()
    for row in conn.execute(_ANOMALY_SQL, (start, db.add_seconds(now, 1))):
        pid, started, client, repo, model = row[:5]
        for m, floor in ANOMALY_METRICS:
            value = row[idx[m]]
            if value is None:
                continue
            base = p95.get((client, m))
            if base is None:
                skipped.add((client, m))
                continue
            if value >= floor and value > factor * base:
                alerts.append({
                    "prompt_id": pid, "started_at": started, "client": client, "repo": repo,
                    "model": model, "metric": m, "value": round(value, 6), "baseline_p95": round(base, 6),
                    "ratio": None if base == 0 else round(value / base, 1),
                })
    alerts.sort(key=lambda a: (-(a["ratio"] or float("inf")), a["started_at"]))
    return {
        "window_days": days, "baseline_days": baseline_days, "factor": factor,
        "alerts": alerts,
        "insufficient_baseline": sorted(f"{c}:{m}" for c, m in skipped),
        "min_baseline_samples": MIN_BASELINE_SAMPLES,
    }


# ---- routing (Prompt Router) ----------------------------------------------

MIN_UNROUTED_PROMPTS = 5   # fewer unrouted prompts than this: no comparison is shown

_ROUTED_SQL = """
SELECT route_strategy, route_tier, COUNT(*), SUM(COALESCE(route_escalated, 0)),
       SUM(input_tokens + cache_read_tokens + cache_write_tokens), SUM(output_tokens)
FROM prompts WHERE started_at >= ? AND route_tier IS NOT NULL AND NOT (prompt_id LIKE 'cph:%' AND status = 'open')
GROUP BY route_strategy, route_tier ORDER BY route_strategy, route_tier
"""

_UNROUTED_SQL = """
SELECT COUNT(*), SUM(input_tokens + cache_read_tokens + cache_write_tokens), SUM(output_tokens)
FROM prompts WHERE started_at >= ? AND client = 'claude-code' AND route_tier IS NULL
  AND status = 'done' AND llm_call_count > 0
"""


def _pct_saved(value, base):
    return None if not base else round(100 * (1 - value / base), 1)


def routing_savings(conn, days=7):
    """Measured tokens per Prompt Router strategy and tier, against unrouted Claude Code prompts.

    Per prompt averages: input (including cache reads and writes) and output tokens. The comparison is
    with the average unrouted prompt in the same window, so it is only indicative: routed and
    unrouted prompts are different tasks.
    """
    since = _since(days)
    n, base_in, base_out = conn.execute(_UNROUTED_SQL, (since,)).fetchone()
    base = None
    if n >= MIN_UNROUTED_PROMPTS:
        base = {"prompts": n, "avg_input_tokens": round(base_in / n), "avg_output_tokens": round(base_out / n)}
    rows = []
    totals = {"prompts": 0, "escalated": 0, "input": 0, "output": 0}
    for strategy, tier, count, esc, tin, tout in conn.execute(_ROUTED_SQL, (since,)):
        avg_in, avg_out = round(tin / count), round(tout / count)
        rows.append({"strategy": strategy, "tier": tier, "prompts": count, "escalated": esc,
                     "avg_input_tokens": avg_in, "avg_output_tokens": avg_out,
                     "saved_input_pct": _pct_saved(avg_in, base and base["avg_input_tokens"]),
                     "saved_output_pct": _pct_saved(avg_out, base and base["avg_output_tokens"])})
        totals["prompts"] += count
        totals["escalated"] += esc
        totals["input"] += tin
        totals["output"] += tout
    total = None
    if totals["prompts"]:
        avg_in, avg_out = round(totals["input"] / totals["prompts"]), round(totals["output"] / totals["prompts"])
        total = {"strategy": "(all)", "tier": "(all)", "prompts": totals["prompts"], "escalated": totals["escalated"],
                 "avg_input_tokens": avg_in, "avg_output_tokens": avg_out,
                 "saved_input_pct": _pct_saved(avg_in, base and base["avg_input_tokens"]),
                 "saved_output_pct": _pct_saved(avg_out, base and base["avg_output_tokens"])}
    return {"window_days": days, "groups": rows, "total": total, "unrouted": base,
            "unrouted_claude_prompts": n, "min_unrouted_prompts": MIN_UNROUTED_PROMPTS}

# ---- AI usage summary for a pull request ----------------------------------------

_PR_SQL = """
SELECT p.prompt_id, p.client, p.session_id, p.started_at, p.model, p.status, p.tool_call_count,
       p.input_tokens, p.output_tokens, p.cache_read_tokens, p.cache_write_tokens, p.ai_units, p.route_tier
FROM prompts p JOIN sessions s ON s.session_id = p.session_id
WHERE s.repo = ? AND s.git_branch = ? AND p.started_at >= ? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')
ORDER BY p.started_at
"""


def pr_usage(conn, repo: str, branch: str, days: int | None = None) -> dict:
    """AI usage recorded on one repository branch: counts, tokens and models (Copilot AI units too).

    Sessions are matched by the repository and branch they started on (a branch switched to mid-session
    is not seen). No prompt text is read."""
    since = _since(days) if days else ""
    rows = conn.execute(_PR_SQL, (repo, branch, since)).fetchall()
    models: dict = {}
    tiers: dict = {}
    out: dict = {"repo": repo, "branch": branch, "window_days": days, "prompts": len(rows),
                 "sessions": len({r[2] for r in rows}), "first": rows[0][3][:10] if rows else None,
                 "last": rows[-1][3][:10] if rows else None, "failed_prompts": 0, "tool_calls": 0,
                 "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0,
                 "total_tokens": 0, "ai_units": 0.0, "clients": {}}
    for (_, client, _, _, model, status, tools, i, o, cr, cw, aiu, tier) in rows:
        out["clients"][client] = out["clients"].get(client, 0) + 1
        if model:
            models[model] = models.get(model, 0) + 1
        if tier:
            tiers[tier] = tiers.get(tier, 0) + 1
        out["failed_prompts"] += status == "error"
        out["tool_calls"] += tools
        out["input_tokens"] += i
        out["output_tokens"] += o
        out["cache_read_tokens"] += cr
        out["cache_write_tokens"] += cw
        out["total_tokens"] += i + o + cr + cw
        out["ai_units"] += aiu or 0
    out["ai_units"] = round(out["ai_units"], 2)
    out["models"] = dict(sorted(models.items(), key=lambda kv: (-kv[1], kv[0])))
    out["route_tiers"] = dict(sorted(tiers.items(), key=lambda kv: (-kv[1], kv[0])))
    return out


def pr_markdown(u: dict) -> str:
    """A short Markdown section for a pull request description."""
    if not u["prompts"]:
        return f"### AI usage\n\nNo AI usage recorded for `{u['repo']}` on `{u['branch']}`.\n"
    period = u["first"] if u["first"] == u["last"] else f"{u['first']} to {u['last']}"
    models = ", ".join(f"{m} ({c})" for m, c in u["models"].items()) or "unknown"
    rows = [("Prompts", f"{u['prompts']} in {u['sessions']} session{'s' if u['sessions'] != 1 else ''} ({period})"),
            ("Models", models),
            ("Tokens", f"{tokens(u['input_tokens'] + u['cache_read_tokens'] + u['cache_write_tokens'])} in "
                       f"({tokens(u['cache_read_tokens'])} cache reads) · {tokens(u['output_tokens'])} out"),
            ("Total tokens", tokens(u["total_tokens"]) + (f" · {u['ai_units']:g} AI units (Copilot)" if u["ai_units"] else "")),
            ("Tool calls", f"{u['tool_calls']}" + (f" · {u['failed_prompts']} failed turns" if u["failed_prompts"] else ""))]
    if u["route_tiers"]:
        rows.append(("Router tiers", ", ".join(f"{t} ({c})" for t, c in u["route_tiers"].items())))
    body = "\n".join(f"| {k} | {v} |" for k, v in rows)
    return ("### AI usage\n\n| | |\n|---|---|\n" + body +
            "\n\n<sub>Recorded locally by Prompt Telemetry for this branch. Token counts only; no prompt text "
            "is included.</sub>\n")


def pr_trailer(u: dict) -> str:
    """One git trailer line, for example `AI-Usage: 23 prompts, 1.2M tokens, claude-sonnet-5-5`."""
    if not u["prompts"]:
        return "AI-Usage: none recorded"
    top = next(iter(u["models"]), "unknown model")
    more = f" +{len(u['models']) - 1}" if len(u["models"]) > 1 else ""
    aiu = f" + {u['ai_units']:g} AIU" if u["ai_units"] else ""
    return f"AI-Usage: {u['prompts']} prompts, {tokens(u['total_tokens'])} tokens{aiu}, {top}{more}"
