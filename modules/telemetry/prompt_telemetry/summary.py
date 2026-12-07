"""Readable summaries in Markdown or JSON, from either store (SQLite or prompts.jsonl).

`summary` writes one on demand; with `summary --auto md,json` the Stop hooks refresh
`summary.md` / `summary.json` in the data directory at most every 10 minutes, so the numbers can be
read in any editor without SQLite tools. Summaries never include prompt previews.
"""
import json
import os
import time

from . import db, settings

AUTO_DAYS = 7
AUTO_MIN_INTERVAL_S = 600
STATS_HEADERS = ["prompts", "input", "output", "cache_read", "cache_write", "tokens", "ai_units", "avg_s"]
_TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
_GROUP_KEYS = {
    "day": lambda p: _local_day(p["started_at"]),
    "repo": lambda p: p.get("repo") or "(unknown)",
    "model": lambda p: p.get("model") or "(none)",
    "client": lambda p: p.get("client"),
    "tier": lambda p: (f"{p['route_strategy']} -> {p['route_tier']}"
                       if p.get("route_strategy") and p.get("route_tier") else "(unrouted)"),
    "session": lambda p: f"{p['session_id']} ({p.get('repo') or '-'})",
}


def _local_day(iso: str) -> str:
    ns = db.to_ns(iso) if iso else None
    return time.strftime("%Y-%m-%d", time.localtime(ns / 1e9)) if ns is not None else "(none)"


def load_prompts(start: str | None, end: str | None) -> list:
    """Prompt dicts in [start, end), oldest first, from whichever store is in use."""
    if settings.store() == "jsonl":
        from .jsonl_store import read_records
        return read_records(start, end)
    from .jsonl_store import PROMPT_COLS
    conn = db.connect()
    try:
        cols = [c for c in PROMPT_COLS if c not in ("repo", "git_branch", "username")]
        sql = (f"SELECT {', '.join('p.' + c for c in cols)}, s.repo, s.git_branch, s.username FROM prompts p "
               "LEFT JOIN sessions s ON s.session_id = p.session_id WHERE NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')")
        params = []
        if start:
            sql += " AND p.started_at >= ?"
            params.append(start)
        if end:
            sql += " AND p.started_at < ?"
            params.append(end)
        rows = conn.execute(sql + " ORDER BY p.started_at, p.prompt_id", params).fetchall()
    finally:
        conn.close()
    return [dict(zip(cols + ["repo", "git_branch", "username"], r)) for r in rows]


def group(prompts: list, by: str) -> list:
    """Rows like `stats`: [key, prompts, input, output, cache_read, cache_write, tokens, ai_units, avg_s]."""
    key = _GROUP_KEYS[by]
    acc: dict = {}
    for p in prompts:
        g = acc.setdefault(key(p), {"n": 0, "tok": [0, 0, 0, 0], "aiu": None, "lat": [], "first": p["started_at"]})
        g["n"] += 1
        for i, k in enumerate(_TOKEN_KEYS):
            g["tok"][i] += int(p.get(k) or 0)
        if p.get("ai_units") is not None:
            g["aiu"] = (g["aiu"] or 0) + p["ai_units"]
        if p.get("latency_ms") is not None:
            g["lat"].append(p["latency_ms"])
    order = sorted(acc, key=lambda k: acc[k]["first"] if by == "session" else str(k), reverse=True)
    return [[k, acc[k]["n"], *acc[k]["tok"], sum(acc[k]["tok"]),
             None if acc[k]["aiu"] is None else round(acc[k]["aiu"], 2),
             round(sum(acc[k]["lat"]) / len(acc[k]["lat"]) / 1000, 1) if acc[k]["lat"] else None] for k in order]


def _total(p: dict) -> int:
    return sum(int(p.get(k) or 0) for k in _TOKEN_KEYS)


def md_table(headers, rows) -> str:
    def cell(v):
        return "" if v is None else str(v).replace("|", "\\|").replace("\n", " ")
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows]
    return "\n".join(lines)


def build(days=AUTO_DAYS, since=None, until=None) -> dict:
    start, end = db.window(days, since, until)
    prompts = load_prompts(start, end)
    budgets = _budgets()
    aiu = [p["ai_units"] for p in prompts if p.get("ai_units") is not None]
    top = sorted(prompts, key=lambda p: -_total(p))[:10]
    return {
        "generated_at": db.now_iso(), "store": settings.store(), "from": start, "until": end,
        "recording": "on" if settings.enabled() else "off",
        "totals": {"prompts": len(prompts), "ai_units": round(sum(aiu), 2) if aiu else None,
                   **{k: sum(int(p.get(k) or 0) for p in prompts) for k in _TOKEN_KEYS},
                   "tokens": sum(_total(p) for p in prompts),
                   "failed_prompts": sum(p.get("status") == "error" for p in prompts)},
        **{f"by_{by}": [dict(zip([by] + STATS_HEADERS, r)) for r in group(prompts, by)]
           for by in ("day", "model", "client", "repo")},
        "budgets": budgets,
        "top_prompts": [{**{k: p.get(k) for k in ("prompt_id", "started_at", "client", "model")},
                         "tokens": _total(p), "output_tokens": p.get("output_tokens"),
                         **{k: p.get(k) for k in ("llm_call_count", "tool_call_count", "route_tier")}} for p in top],
    }


def _budgets() -> list:
    """Budget status for the summary (overall and configured repositories; not tied to a folder)."""
    from . import budget
    if settings.store() == "jsonl":
        return budget.status(None)[0]
    conn = db.connect()
    try:
        return budget.status(conn)[0]
    finally:
        conn.close()


def render_md(s: dict) -> str:
    t = s["totals"]
    span = f"{s['from'] or 'the beginning'} to {s['until'] or 'now'}"
    out = ["# Prompt Telemetry summary", "",
           f"Generated {s['generated_at']} · {span} (UTC) · storage: {s['store']} · recording: {s['recording']}", "",
           f"**{t['prompts']} prompts** · {t['tokens']:,} tokens ({t['input_tokens']:,} in, "
           f"{t['output_tokens']:,} out, {t['cache_read_tokens']:,} cache reads, {t['cache_write_tokens']:,} cache writes)"
           + (f" · {t['ai_units']} Copilot AI units" if t["ai_units"] else "")
           + (f" · {t['failed_prompts']} failed turns" if t["failed_prompts"] else "")]
    for by in ("day", "model", "client", "repo"):
        rows = [list(r.values()) for r in s[f"by_{by}"]]
        out += ["", f"## By {by}", "", md_table([by] + STATS_HEADERS, rows) if rows else "_No prompts._"]
    if s.get("budgets"):
        out += ["", "## Budgets", "", md_table(["scope", "period", "used_tokens", "limit_tokens", "used", "state"],
                                               [[b["scope"], b["period"], b["used"], b["limit"],
                                                 f"{b['pct']}%", b["state"]] for b in s["budgets"]])]
    if s["top_prompts"]:
        cols = list(s["top_prompts"][0])
        out += ["", "## Largest prompts (tokens)", "", md_table(cols, [list(p.values()) for p in s["top_prompts"]])]
    out += ["", "Tokens are input + output + cache reads + cache writes. Copilot also reports AI units.", ""]
    return "\n".join(out)


def render(s: dict, fmt: str) -> str:
    return render_md(s) if fmt == "md" else json.dumps(s, indent=2) + "\n"


def write(text: str, path: str):
    path = os.path.expanduser(path)
    tmp = f"{path}.tmp-{os.getpid()}"
    fd = db.private_open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def auto_path(fmt: str) -> str:
    return os.path.join(db.home(), f"summary.{fmt}")


def refresh_auto(force=False) -> list:
    """Rewrite the configured summary files if they are older than 10 minutes."""
    written: list = []
    formats = settings.summary_formats()
    if not formats:
        return written
    stale = [f for f in formats if force or not os.path.exists(auto_path(f))
             or time.time() - os.path.getmtime(auto_path(f)) >= AUTO_MIN_INTERVAL_S]
    if not stale:
        return written
    s = build(AUTO_DAYS)
    for fmt in stale:
        write(render(s, fmt), auto_path(fmt))
        written.append(auto_path(fmt))
    return written
