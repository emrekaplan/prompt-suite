"""Derived signals over local telemetry: avoidable cache rebuilds and cost/tool-count outliers.

Everything here is computed from data already in the database (token counts, timestamps, prices);
nothing new is stored and no prompt text is read.
"""
import math

from . import db, settings
from .prices import lookup, price_call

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
         l.cache_write_1h_tokens AS cw1h, l.price_id,
         LAG(l.ts) OVER (PARTITION BY p.session_id ORDER BY l.ts, l.call_key) AS prev_ts
  FROM llm_calls l JOIN prompts p ON p.prompt_id = l.prompt_id
  WHERE l.is_subagent = 0 AND l.ts IS NOT NULL AND p.prompt_id NOT LIKE 'cph:%'
    AND p.session_id IN (SELECT session_id FROM prompts WHERE started_at >= ?)
)
SELECT c.prompt_id, c.session_id, c.ts, c.prev_ts, c.cr, c.cw, c.cw1h,
       pr.cache_write_5m_per_m, pr.cache_write_1h_per_m, pr.cache_read_per_m
FROM c JOIN prompts p ON p.prompt_id = c.prompt_id
LEFT JOIN prices pr ON pr.price_id = c.price_id
WHERE p.started_at >= ? AND c.prev_ts IS NOT NULL AND c.cw >= ?
ORDER BY c.ts
"""

_HOUR_CACHE_SESSIONS_SQL = """
SELECT DISTINCT p.session_id FROM llm_calls l JOIN prompts p ON p.prompt_id = l.prompt_id
WHERE l.cache_write_1h_tokens > 0 AND p.session_id IN (SELECT session_id FROM prompts WHERE started_at >= ?)
"""

_PROMPT_SQL = """
SELECT p.prompt_id, p.started_at, p.client, COALESCE(s.repo, '(unknown)'), COALESCE(p.model, '(none)'),
       p.cost_usd, p.cache_read_tokens, p.cache_write_tokens, p.llm_call_count
FROM prompts p LEFT JOIN sessions s ON s.session_id = p.session_id
WHERE p.started_at >= ? AND p.prompt_id NOT LIKE 'cph:%'
"""


def _since(days):
    return db.add_seconds(db.now_iso(), -days * 86400)


def find_waste(conn, days=7, limit=20, min_rebuild_tokens=REBUILD_MIN_TOKENS):
    """Find prompts whose cache was rebuilt from scratch, or where caching is not paying off.

    A *rebuild* is a main-thread call that is not the session's first call, writes a large cache
    block and reads almost none of it back. Its estimated waste is the cache-write premium over a
    cache hit for the same tokens. Idle gaps longer than the cache lifetime explain a rebuild and
    are often unavoidable; rebuilds inside the lifetime point at something invalidating the cache.
    """
    since = _since(days)
    findings: dict[str, dict] = {}
    per_session: dict[str, int] = {}
    # A session that writes 1-hour cache entries keeps its cache for an hour, not 5 minutes.
    hour_cache = {r[0] for r in conn.execute(_HOUR_CACHE_SESSIONS_SQL, (since,))}
    for pid, sid, ts, prev_ts, cr, cw, cw1h, p5, p1h, pread in conn.execute(
            _REBUILD_SQL, (since, since, min_rebuild_tokens)):
        if cr / (cr + cw) >= REBUILD_MAX_READ_SHARE:
            continue
        gap_s = (db.ms_between(prev_ts, ts) or 0) / 1000
        f = findings.setdefault(pid, {"rebuilds": 0, "rebuilt_tokens": 0, "longest_gap_s": 0.0,
                                      "est_waste_usd": None, "idle_gap_rebuilds": 0})
        f["rebuilds"] += 1
        f["rebuilt_tokens"] += cw
        f["longest_gap_s"] = max(f["longest_gap_s"], gap_s)
        f["idle_gap_rebuilds"] += gap_s > (CACHE_TTL_1H_S if sid in hour_cache else CACHE_TTL_S)
        per_session[sid] = per_session.get(sid, 0) + 1
        if p5 is not None:
            cw1h = min(cw1h, cw)
            premium = ((cw - cw1h) * p5 + cw1h * p1h - cw * pread) / 1e6
            f["est_waste_usd"] = (f["est_waste_usd"] or 0.0) + max(0.0, premium)

    total_cost = 0.0
    rows = []
    for pid, started, client, repo, model, cost, cr, cw, calls in conn.execute(_PROMPT_SQL, (since,)):
        total_cost += cost or 0.0
        signals = []
        f = findings.get(pid)
        if f:
            signals.append("cache_rebuild")
        if cw >= WRITE_HEAVY_MIN_TOKENS and cw > cr and calls >= WRITE_HEAVY_MIN_CALLS:
            signals.append("write_heavy")
        if not signals:
            continue
        f = f or {"rebuilds": 0, "rebuilt_tokens": 0, "longest_gap_s": 0.0,
                  "est_waste_usd": None, "idle_gap_rebuilds": 0}
        rows.append({
            "prompt_id": pid, "started_at": started, "client": client, "repo": repo, "model": model,
            "signals": signals, "rebuilds": f["rebuilds"], "rebuilt_tokens": f["rebuilt_tokens"],
            "longest_gap_s": round(f["longest_gap_s"], 1),
            "rebuilds_after_idle": f["idle_gap_rebuilds"],
            "rebuilds_while_cache_live": f["rebuilds"] - f["idle_gap_rebuilds"],
            "est_waste_usd": None if f["est_waste_usd"] is None else round(f["est_waste_usd"], 6),
            "cost_usd": None if cost is None else round(cost, 6),
            "cache_read_tokens": cr, "cache_write_tokens": cw,
        })
    rows.sort(key=lambda r: (-(r["est_waste_usd"] or 0.0), -r["rebuilt_tokens"], r["started_at"]))
    waste = sum(r["est_waste_usd"] or 0.0 for r in rows)
    return {
        "window_days": days,
        "total_cost_usd": round(total_cost, 6),
        "estimated_waste_usd": round(waste, 6),
        "flagged_prompts": len(rows),
        "sessions_with_repeated_rebuilds": sum(1 for n in per_session.values() if n >= 2),
        "findings": rows[:limit],
    }


# ---- anomaly alerts -----------------------------------------------------

MIN_BASELINE_SAMPLES = 20
# (metric column, absolute floor): a ratio alone is noise when the baseline is tiny.
ANOMALY_METRICS = (("cost_usd", 0.25), ("tool_call_count", 25), ("llm_call_count", 25))

_ANOMALY_SQL = """
SELECT p.prompt_id, p.started_at, p.client, COALESCE(s.repo, '(unknown)'), COALESCE(p.model, '(none)'),
       p.cost_usd, p.tool_call_count, p.llm_call_count
FROM prompts p LEFT JOIN sessions s ON s.session_id = p.session_id
WHERE p.started_at >= ? AND p.started_at < ? AND p.prompt_id NOT LIKE 'cph:%'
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
    idx = {"cost_usd": 5, "tool_call_count": 6, "llm_call_count": 7}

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


# ---- routing savings ----------------------------------------------------

DEFAULT_BASELINE = "claude-opus-5-5"   # used when config.json has no routing_baseline


def baseline_model(cfg: dict | None = None) -> str:
    """The routing baseline: config.json `routing_baseline`, else DEFAULT_BASELINE."""
    value = (settings.load() if cfg is None else cfg).get("routing_baseline")
    return value if isinstance(value, str) and value.strip() else DEFAULT_BASELINE


def set_baseline_model(conn, model: str | None):
    """Save the routing baseline (None or "" restores the default). The model must have a price."""
    cfg = settings.load()
    if model:
        if lookup(conn, model, None) is None:
            raise ValueError(f"no price for baseline model {model!r}")
        cfg["routing_baseline"] = model
    else:
        cfg.pop("routing_baseline", None)
    settings.save(cfg)

_ROUTED_CALLS_SQL = """
SELECT p.prompt_id, p.route_strategy, p.route_tier, p.route_escalated, l.model, l.ts,
       l.input_tokens, l.output_tokens, l.cache_read_tokens, l.cache_write_tokens,
       l.cache_write_1h_tokens, l.cost_usd
FROM prompts p LEFT JOIN llm_calls l ON l.prompt_id = p.prompt_id
WHERE p.started_at >= ? AND p.route_tier IS NOT NULL
"""


def routing_savings(conn, days=7, baseline=None):
    """Measured cost per Prompt Router strategy and tier, against the same tokens at baseline prices.

    The baseline re-prices each call's own token counts at the baseline model's prices. It is an
    estimate: a different model would not have used exactly the same tokens. Calls that either
    price cannot cover are left out of both sums and counted as unpriced.
    """
    baseline = baseline or baseline_model()
    if lookup(conn, baseline, None) is None:
        raise ValueError(f"no price for baseline model {baseline!r}")
    since = _since(days)
    groups: dict[tuple, dict] = {}
    for pid, strategy, tier, esc, model, ts, i, o, cr, cw, cw1h, cost in conn.execute(_ROUTED_CALLS_SQL, (since,)):
        g = groups.setdefault((strategy, tier), {"prompts": set(), "escalated": set(), "cost_usd": 0.0,
                                                 "baseline_usd": 0.0, "unpriced_calls": 0})
        g["prompts"].add(pid)
        if esc:
            g["escalated"].add(pid)
        if model is None and ts is None:  # prompt with no calls (LEFT JOIN)
            continue
        base, _ = price_call(conn, baseline, ts, i, o, cr, cw, cw1h)
        if cost is None or base is None:
            g["unpriced_calls"] += 1
            continue
        g["cost_usd"] += cost
        g["baseline_usd"] += base

    def row(strategy, tier, g):
        saved = None if not g["baseline_usd"] else round(100 * (1 - g["cost_usd"] / g["baseline_usd"]), 1)
        return {"strategy": strategy, "tier": tier, "prompts": len(g["prompts"]),
                "escalated": len(g["escalated"]), "cost_usd": round(g["cost_usd"], 6),
                "baseline_usd": round(g["baseline_usd"], 6), "saved_pct": saved,
                "unpriced_calls": g["unpriced_calls"]}

    rows = [row(s, t, g) for (s, t), g in sorted(groups.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or ""))]
    total = {"prompts": set(), "escalated": set(), "cost_usd": 0.0, "baseline_usd": 0.0, "unpriced_calls": 0}
    for g in groups.values():
        total["prompts"] |= g["prompts"]
        total["escalated"] |= g["escalated"]
        for k in ("cost_usd", "baseline_usd", "unpriced_calls"):
            total[k] += g[k]
    unrouted = conn.execute("SELECT COUNT(*) FROM prompts WHERE started_at >= ? AND client = 'claude-code' "
                            "AND route_tier IS NULL", (since,)).fetchone()[0]
    return {"window_days": days, "baseline_model": baseline, "groups": rows,
            "total": row("(all)", "(all)", total), "unrouted_claude_prompts": unrouted}
