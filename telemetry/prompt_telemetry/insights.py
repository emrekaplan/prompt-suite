"""Derived signals over local telemetry: avoidable cache rebuilds and cost/tool-count outliers.

Everything here is computed from data already in the database (token counts, timestamps, prices);
nothing new is stored and no prompt text is read.
"""
import math
import re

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


# ---- model-fit advisor ----------------------------------------------------

FIT_MAX_OUTPUT = 1500   # output tokens per prompt (all its calls) at or below which a turn counts as small
FIT_MAX_TOOLS = 2       # tool calls per prompt at or below which a turn counts as small
FIT_FAMILIES = ("sonnet", "haiku")

_MODEL_RE = re.compile(r"^claude-([a-z]+)-(\d+)(?:-(\d+))?$")

_FIT_SQL = """
SELECT p.prompt_id, p.model, p.output_tokens, p.tool_call_count, p.cost_usd, p.cost_incomplete,
       l.model, l.ts, l.input_tokens, l.output_tokens, l.cache_read_tokens, l.cache_write_tokens,
       l.cache_write_1h_tokens
FROM prompts p JOIN llm_calls l ON l.prompt_id = p.prompt_id
WHERE p.started_at >= ? AND p.client = 'claude-code' AND p.status = 'done' AND p.cost_usd IS NOT NULL
  AND p.prompt_id NOT LIKE 'cph:%'
ORDER BY p.prompt_id
"""


def latest_models(conn, families=FIT_FAMILIES) -> list:
    """Newest priced model id per family, from the price table (so no model id is hard-coded):
    for example ['claude-sonnet-5-5', 'claude-haiku-5-5']."""
    best: dict = {}
    for (prefix,) in conn.execute("SELECT DISTINCT model_prefix FROM prices"):
        m = _MODEL_RE.match(prefix)
        if m and m[1] in families:
            key = (int(m[2]), int(m[3] or 0))
            if m[1] not in best or key > best[m[1]][0]:
                best[m[1]] = (key, prefix)
    return [best[f][1] for f in families if f in best]


def _out_price(conn, model, ts):
    r = lookup(conn, model, ts)
    return None if r is None else r[5]


def model_fit(conn, days=30, max_output=FIT_MAX_OUTPUT, max_tools=FIT_MAX_TOOLS, targets=None):
    """Small Claude Code turns run on a model pricier than a cheaper target, re-priced at each target.

    A turn is small when its total output tokens and tool calls are at or below the thresholds and it
    finished normally. Re-pricing keeps each call's own token counts, so it is an estimate: a smaller
    model may use more or fewer tokens, and it may not answer as well. Only turns whose every call is
    priced are counted, and a target counts only for turns whose model has a higher output price.
    """
    targets = list(targets) if targets else latest_models(conn)
    for t in targets:
        if lookup(conn, t, None) is None:
            raise ValueError(f"no price for target model {t!r}")
    since = _since(days)
    prompts: dict = {}
    for row in conn.execute(_FIT_SQL, (since,)):
        pid, model, out, tools, cost, incomplete = row[:6]
        p = prompts.setdefault(pid, {"model": model, "small": out <= max_output and tools <= max_tools,
                                     "cost": cost, "ok": not incomplete, "calls": []})
        p["calls"].append(row[6:])
    groups: dict = {}
    for p in prompts.values():
        g = groups.setdefault(p["model"] or "(none)", {"prompts": 0, "small_prompts": 0, "small_cost_usd": 0.0,
                                                       "alternatives": {t: {"prompts": 0, "cost_usd": 0.0,
                                                                            "actual_usd": 0.0} for t in targets}})
        g["prompts"] += 1
        if not (p["small"] and p["ok"]):
            continue
        g["small_prompts"] += 1
        g["small_cost_usd"] += p["cost"]
        first_ts = p["calls"][0][1]
        for t in targets:
            main, target = _out_price(conn, p["model"], first_ts), _out_price(conn, t, first_ts)
            if main is None or target is None or target >= main:
                continue  # the turn's model is not pricier than this target
            total: float | None = 0.0
            for model, ts, i, o, cr, cw, cw1h in p["calls"]:
                mine = _out_price(conn, model, ts)
                # calls already at or below the target's price (for example a Haiku subagent) stay as they are
                tp = _out_price(conn, t, ts)
                cheaper = t if mine is not None and tp is not None and tp < mine else model
                cost = price_call(conn, cheaper, ts, i, o, cr, cw, cw1h)[0]
                if cost is None:
                    total = None
                    break
                total += cost
            if total is not None:
                a = g["alternatives"][t]
                a["prompts"] += 1
                a["cost_usd"] += total
                a["actual_usd"] += p["cost"]

    def finish(a):
        saved = a["actual_usd"] - a["cost_usd"]
        return {"prompts": a["prompts"], "actual_usd": round(a["actual_usd"], 6), "cost_usd": round(a["cost_usd"], 6),
                "saved_usd": round(saved, 6),
                "saved_pct": round(100 * saved / a["actual_usd"], 1) if a["actual_usd"] else None}

    rows = [{"model": m, "prompts": g["prompts"], "small_prompts": g["small_prompts"],
             "small_cost_usd": round(g["small_cost_usd"], 6),
             "alternatives": {t: finish(a) for t, a in g["alternatives"].items()}}
            for m, g in sorted(groups.items(), key=lambda kv: -kv[1]["small_cost_usd"])]
    return {"window_days": days, "max_output_tokens": max_output, "max_tool_calls": max_tools,
            "targets": targets, "groups": rows,
            "note": "Estimate: each call's own tokens re-priced at the target. A smaller model may use different "
                    "token counts and may not answer as well; check quality before switching."}


# ---- AI usage summary for a pull request ----------------------------------------

_PR_SQL = """
SELECT p.prompt_id, p.client, p.session_id, p.started_at, p.model, p.status, p.tool_call_count,
       p.input_tokens, p.output_tokens, p.cache_read_tokens, p.cache_write_tokens, p.cost_usd,
       p.cost_incomplete, p.ai_units, p.route_tier
FROM prompts p JOIN sessions s ON s.session_id = p.session_id
WHERE s.repo = ? AND s.git_branch = ? AND p.started_at >= ? AND p.prompt_id NOT LIKE 'cph:%'
ORDER BY p.started_at
"""


def pr_usage(conn, repo: str, branch: str, days: int | None = None) -> dict:
    """AI usage recorded on one repository branch: counts, tokens, models and estimated cost.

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
                 "cost_usd": 0.0, "cost_incomplete": False, "ai_units": 0.0, "clients": {}}
    for (_, client, _, _, model, status, tools, i, o, cr, cw, cost, incomplete, aiu, tier) in rows:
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
        out["cost_usd"] += cost or 0
        out["cost_incomplete"] |= bool(incomplete) or (cost is None and aiu is None)
        out["ai_units"] += aiu or 0
    out["cost_usd"] = round(out["cost_usd"], 4)
    out["ai_units"] = round(out["ai_units"], 2)
    out["models"] = dict(sorted(models.items(), key=lambda kv: (-kv[1], kv[0])))
    out["route_tiers"] = dict(sorted(tiers.items(), key=lambda kv: (-kv[1], kv[0])))
    return out


def _n(v: float) -> str:
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= size:
            return f"{v / size:.1f}{unit}"
    return str(int(v))


def _cost_text(u: dict) -> str:
    parts = []
    if u["cost_usd"] or not u["ai_units"]:
        parts.append(f"${u['cost_usd']:.2f} API-equivalent")
    if u["ai_units"]:
        parts.append(f"{u['ai_units']:g} AI units (Copilot)")
    return " + ".join(parts) + (" (some calls unpriced)" if u["cost_incomplete"] else "")


def pr_markdown(u: dict) -> str:
    """A short Markdown section for a pull request description."""
    if not u["prompts"]:
        return f"### AI usage\n\nNo AI usage recorded for `{u['repo']}` on `{u['branch']}`.\n"
    period = u["first"] if u["first"] == u["last"] else f"{u['first']} to {u['last']}"
    models = ", ".join(f"{m} ({c})" for m, c in u["models"].items()) or "unknown"
    rows = [("Prompts", f"{u['prompts']} in {u['sessions']} session{'s' if u['sessions'] != 1 else ''} ({period})"),
            ("Models", models),
            ("Tokens", f"{_n(u['input_tokens'] + u['cache_read_tokens'] + u['cache_write_tokens'])} in "
                       f"({_n(u['cache_read_tokens'])} cache reads) · {_n(u['output_tokens'])} out"),
            ("Est. cost", _cost_text(u)),
            ("Tool calls", f"{u['tool_calls']}" + (f" · {u['failed_prompts']} failed turns" if u["failed_prompts"] else ""))]
    if u["route_tiers"]:
        rows.append(("Router tiers", ", ".join(f"{t} ({c})" for t, c in u["route_tiers"].items())))
    body = "\n".join(f"| {k} | {v} |" for k, v in rows)
    return ("### AI usage\n\n| | |\n|---|---|\n" + body +
            "\n\n<sub>Recorded locally by Prompt Telemetry for this branch. Costs are estimates; no prompt text "
            "is included.</sub>\n")


def pr_trailer(u: dict) -> str:
    """One git trailer line, for example `AI-Usage: 23 prompts, $3.41 est., claude-sonnet-5-5`."""
    if not u["prompts"]:
        return "AI-Usage: none recorded"
    top = next(iter(u["models"]), "unknown model")
    more = f" +{len(u['models']) - 1}" if len(u["models"]) > 1 else ""
    parts = ([f"${u['cost_usd']:.2f} est."] if u["cost_usd"] or not u["ai_units"] else []) + \
        ([f"{u['ai_units']:g} AIU"] if u["ai_units"] else [])
    cost = " + ".join(parts)
    return f"AI-Usage: {u['prompts']} prompts, {cost}, {top}{more}"
