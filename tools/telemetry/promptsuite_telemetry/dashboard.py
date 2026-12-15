import html
import math
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

from . import db, insights
from .budget import tokens


def _percentile(values, percentile):
    if not values:
        return None
    values = sorted(values)
    index = max(0, math.ceil(percentile * len(values)) - 1)
    return values[index]


def _groups(conn, since, expression, join=""):
    return conn.execute(
        f"""SELECT {expression} AS label, COUNT(*) AS prompts,
                   SUM(p.input_tokens+p.output_tokens+p.cache_read_tokens+p.cache_write_tokens) AS tokens,
                   COALESCE(SUM(p.ai_units),0.0) AS ai_units,
                   SUM(p.output_tokens) AS output_tokens
            FROM prompts p {join}
            WHERE p.started_at>=? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')
            GROUP BY label ORDER BY label""",
        (since,),
    ).fetchall()


def _number(value):
    return f"{int(value or 0):,}"


def _duration(value):
    return "-" if value is None else f"{value / 1000:.1f}s"


def _bars(rows, value_index, with_aiu=False):
    if not rows:
        return '<p class="empty">No telemetry in this period.</p>'
    values = [float(row[value_index] or 0) for row in rows]
    largest = max(values) or 1
    items = []
    for row, value in zip(rows, values):
        label = html.escape(str(row[0] or "(unknown)"))
        display = tokens(value) if with_aiu else _number(value)
        if with_aiu and float(row[3] or 0):
            display += f" / {float(row[3]):.2f} AIU"
        width = 100 * value / largest
        items.append(
            f'<li><div class="bar-label"><span>{label}</span><strong>{display}</strong></div>'
            f'<div class="track"><span style="width:{width:.2f}%"></span></div></li>'
        )
    return f'<ol class="bars">{"".join(items)}</ol>'


def _days(days):
    today = date.today()
    return [(today - timedelta(days=n)).isoformat() for n in range(days - 1, -1, -1)]


def _columns(points, fmt, title, scale=None):
    """One-series column chart as inline SVG: one column per day (missing days are 0), a hairline
    baseline, the largest value labelled on its cap, and a hover tooltip (<title>) per column."""
    if not points or not any(v for _, v in points):
        return '<p class="empty">No telemetry in this period.</p>'
    w, h, top, bottom = 640, 180, 22, 24
    plot = h - top - bottom
    slot = w / len(points)
    bar = min(24.0, max(2.0, slot - 2))  # thin marks, at least a 2px surface gap
    peak = scale or max(v for _, v in points) or 1
    peak_i = max(range(len(points)), key=lambda i: points[i][1])
    marks, labels = [], []
    for i, (day, value) in enumerate(points):
        x = i * slot + (slot - bar) / 2
        bh = plot * value / peak
        y = top + plot - bh
        r = min(4.0, bar / 2, bh)
        tip = html.escape(f"{day}: {fmt(value)}")
        # rounded data end, square at the baseline; the hit target is the full slot height
        marks.append(f'<g><title>{tip}</title><rect x="{i * slot:.1f}" y="{top}" width="{slot:.1f}" '
                     f'height="{plot}" fill="transparent"/>'
                     + (f'<path d="M{x:.1f},{top + plot} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} '
                        f'H{x + bar - r:.1f} Q{x + bar:.1f},{y:.1f} {x + bar:.1f},{y + r:.1f} V{top + plot} Z" '
                        f'class="col"/>' if bh > 0 else "") + "</g>")
        if i == peak_i:
            labels.append(f'<text x="{x + bar / 2:.1f}" y="{y - 6:.1f}" text-anchor="middle">{html.escape(fmt(value))}</text>')
    step = max(1, math.ceil(len(points) / 7))
    for i in range(0, len(points), step):
        labels.append(f'<text x="{i * slot + slot / 2:.1f}" y="{h - 6}" text-anchor="middle" class="tick">'
                      f'{points[i][0][5:]}</text>')
    return (f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(title)}">'
            f'<line x1="0" x2="{w}" y1="{top + plot}" y2="{top + plot}" class="axis"/>'
            + "".join(marks) + "".join(labels) + "</svg>")


def _table(headers, rows):
    head = "".join(f"<th>{html.escape(header)}</th>" for header in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in row) + "</tr>"
        for row in rows
    )
    if not body:
        body = f'<tr><td colspan="{len(headers)}">No data</td></tr>'
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _render(conn, days, generated_at):
    since = db.local_day_start(days)
    summary = conn.execute(
        """SELECT COUNT(*), COALESCE(SUM(p.output_tokens),0), COALESCE(SUM(p.ai_units),0.0),
                  SUM(p.input_tokens+p.output_tokens+p.cache_read_tokens+p.cache_write_tokens)
           FROM prompts p WHERE p.started_at>=? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')""",
        (since,),
    ).fetchone()
    latencies = [row[0] for row in conn.execute(
        """SELECT latency_ms FROM prompts
           WHERE started_at>=? AND NOT (prompt_id LIKE 'cph:%' AND status = 'open') AND latency_ms IS NOT NULL
           ORDER BY latency_ms""",
        (since,),
    )]
    failures = conn.execute(
        """SELECT COUNT(*) FILTER (WHERE t.status='error'),
                  COUNT(*) FILTER (WHERE t.status IN ('ok','error')), COUNT(*)
           FROM tool_calls t JOIN prompts p ON p.prompt_id=t.prompt_id
           WHERE p.started_at>=? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')""",
        (since,),
    ).fetchone()
    daily = _groups(conn, since, "date(p.started_at,'localtime')")
    cache = {row[0]: row[1:] for row in conn.execute(
        """SELECT date(started_at,'localtime'), SUM(cache_read_tokens),
                  SUM(input_tokens + cache_read_tokens + cache_write_tokens)
           FROM prompts WHERE started_at>=? AND NOT (prompt_id LIKE 'cph:%' AND status = 'open') GROUP BY 1""", (since,))}
    by_day = {row[0]: row for row in daily}
    token_points = [(d, float(by_day[d][2] or 0) if d in by_day else 0.0) for d in _days(days)]
    hit_points = [(d, 100 * cache[d][0] / cache[d][1] if d in cache and cache[d][1] else 0.0) for d in _days(days)]
    read_total = sum(v[0] or 0 for v in cache.values())
    input_total = sum(v[1] or 0 for v in cache.values())
    hit_ratio = f"{100 * read_total / input_total:.0f}%" if input_total else "-"
    failed_turns = conn.execute(
        """SELECT COALESCE(error_type, '(no type)'), COUNT(*),
                  COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens + cache_write_tokens), 0) FROM prompts
           WHERE started_at>=? AND NOT (prompt_id LIKE 'cph:%' AND status = 'open') AND status='error' GROUP BY 1 ORDER BY 2 DESC""",
        (since,)).fetchall()
    tool_tokens = conn.execute(
        """SELECT COALESCE(t.name, '(unnamed)'), COUNT(*), COUNT(*) FILTER (WHERE t.status='error'),
                  COUNT(*) FILTER (WHERE t.status IN ('ok','error')), COUNT(DISTINCT t.prompt_id),
                  (SELECT COALESCE(SUM(p2.input_tokens + p2.output_tokens + p2.cache_read_tokens +
                                       p2.cache_write_tokens), 0) FROM prompts p2 WHERE p2.prompt_id IN
                     (SELECT t2.prompt_id FROM tool_calls t2 WHERE COALESCE(t2.name, '(unnamed)') =
                      COALESCE(t.name, '(unnamed)')) AND p2.started_at>=?)
           FROM tool_calls t JOIN prompts p ON p.prompt_id=t.prompt_id
           WHERE p.started_at>=? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')
           GROUP BY 1 ORDER BY 6 DESC, 2 DESC LIMIT 15""", (since, since)).fetchall()
    tool_rows = [[name, _number(calls), _number(fails), f"{100 * fails / known:.1f}%" if known else "-",
                  _number(prompts), tokens(used)] for name, calls, fails, known, prompts, used in tool_tokens]
    waste = insights.find_waste(conn, days=days, limit=5)
    waste_rows = [[w["started_at"][:19], w["repo"], ", ".join(w["signals"]), _number(w["rebuilt_tokens"]),
                   _number(w["rebuilt_while_cache_live_tokens"]), _number(w["total_tokens"])] for w in waste["findings"]]
    anomalies = insights.find_anomalies(conn, days=days)
    alert_rows = [[a["started_at"][:19], a["client"], a["repo"], a["metric"], a["value"], a["baseline_p95"],
                   "-" if a["ratio"] is None else f"{a['ratio']}x"] for a in anomalies["alerts"][:10]]
    failed_rows = [[kind, _number(n), tokens(used)] for kind, n, used in failed_turns]
    repos = _groups(
        conn, since, "COALESCE(s.repo,'(unknown)')",
        "LEFT JOIN sessions s ON s.session_id=p.session_id",
    )
    models = _groups(conn, since, "COALESCE(p.model,'(none)')")
    recent = conn.execute(
        """SELECT substr(p.started_at,1,19), p.client, p.status, COALESCE(p.model,'(none)'),
                  p.latency_ms, p.tool_call_count,
                  p.input_tokens + p.output_tokens + p.cache_read_tokens + p.cache_write_tokens, p.ai_units
           FROM prompts p
           WHERE p.started_at>=? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')
           ORDER BY p.started_at DESC LIMIT 20""",
        (since,),
    ).fetchall()
    recent_rows = [
        [row[0], row[1], row[2], row[3], _duration(row[4]), _number(row[5]),
         _number(row[6]), "-" if row[7] is None else f"{row[7]:.2f}"]
        for row in recent
    ]
    p50, p95 = _percentile(latencies, .5), _percentile(latencies, .95)
    failed, known_tools, tools = failures
    failure_rate = f"{100 * failed / known_tools:.1f}%" if known_tools else "-"
    repo_table = [
        [row[0] or "(unknown)", _number(row[1]), _number(row[2]), _number(row[4]), f"{row[3]:.2f}"]
        for row in sorted(repos, key=lambda row: row[2] or 0, reverse=True)
    ]
    model_table = [
        [row[0] or "(none)", _number(row[1]), _number(row[2]), _number(row[4]), f"{row[3]:.2f}"]
        for row in sorted(models, key=lambda row: row[2] or 0, reverse=True)
    ]
    generated = html.escape(generated_at)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>PromptSuite Telemetry Dashboard</title>
<style>
:root {{ color-scheme: light dark; --bg:#f5f7fb; --card:#fff; --ink:#172033; --muted:#667085;
  --line:#dfe4ec; --accent:#5b6cf9; --good:#087443; --bad:#c43232; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#11151d; --card:#1a202b; --ink:#edf1f7;
  --muted:#aab3c2; --line:#303949; }} }}
* {{ box-sizing:border-box }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:14px/1.5 system-ui,-apple-system,sans-serif }}
main {{ width:min(1180px,calc(100% - 32px)); margin:0 auto; padding:40px 0 64px }}
h1 {{ margin:0; font-size:clamp(26px,4vw,40px) }} h2 {{ margin-top:0; font-size:18px }}
.meta {{ color:var(--muted); margin:4px 0 28px }}
.cards,.grid {{ display:grid; gap:16px }}
.cards {{ grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); margin-bottom:16px }}
.grid {{ grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); margin:16px 0 }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:20px; overflow:hidden }}
.metric {{ color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.05em }}
.value {{ font-size:26px; font-weight:700; margin-top:5px }} .detail {{ color:var(--muted); font-size:12px }}
.bars {{ list-style:none; margin:0; padding:0 }} .bars li + li {{ margin-top:12px }}
.bar-label {{ display:flex; justify-content:space-between; gap:12px }}
.track {{ height:7px; margin-top:5px; background:var(--line); border-radius:5px; overflow:hidden }}
.track span {{ display:block; height:100%; background:var(--accent); border-radius:5px }}
table {{ border-collapse:collapse; width:100% }} th,td {{ padding:9px 8px; text-align:left; border-bottom:1px solid var(--line);
  vertical-align:top; word-break:break-word }} th {{ color:var(--muted); font-size:12px }}
.empty {{ color:var(--muted) }} .wide {{ grid-column:1/-1; overflow:auto }}
footer {{ color:var(--muted); font-size:12px; margin-top:18px }}
.chart {{ width:100%; height:auto; display:block }} .chart .col {{ fill:var(--accent) }}
.chart .axis {{ stroke:var(--line); stroke-width:1 }} .chart text {{ fill:var(--ink); font-size:11px }}
.chart .tick {{ fill:var(--muted) }} .chart g:hover .col {{ opacity:.8 }}
</style>
</head>
<body><main>
<header><h1>PromptSuite Telemetry Dashboard</h1><p class="meta">Last {days} days &middot; generated {generated}</p></header>
<section class="cards">
  <div class="card"><div class="metric">Prompts</div><div class="value">{_number(summary[0])}</div></div>
  <div class="card"><div class="metric">Tokens</div><div class="value">{_number(summary[3])}</div></div>
  <div class="card"><div class="metric">Output tokens</div><div class="value">{_number(summary[1])}</div></div>
  <div class="card"><div class="metric">Copilot AI units</div><div class="value">{summary[2]:.2f}</div></div>
  <div class="card"><div class="metric">Latency p50</div><div class="value">{_duration(p50)}</div></div>
  <div class="card"><div class="metric">Latency p95</div><div class="value">{_duration(p95)}</div></div>
  <div class="card"><div class="metric">Tool failure rate</div><div class="value">{failure_rate}</div><div class="detail">{failed} of {known_tools} known outcomes; {tools - known_tools} unknown</div></div>
  <div class="card"><div class="metric">Cache hit ratio</div><div class="value">{hit_ratio}</div><div class="detail">cache reads / all input tokens</div></div>
  <div class="card"><div class="metric">Rebuilt cache tokens</div><div class="value">{tokens(waste["rebuilt_tokens"])}</div><div class="detail">{waste["flagged_prompts"]} prompts flagged (see <code>waste</code>)</div></div>
  <div class="card"><div class="metric">Anomaly alerts</div><div class="value">{len(anomalies["alerts"])}</div><div class="detail">above 3&times; your own p95 (see <code>alerts</code>)</div></div>
  <div class="card"><div class="metric">Failed turns</div><div class="value">{_number(sum(r[1] for r in failed_turns))}</div><div class="detail">ended on an API error</div></div>
</section>
<section class="grid">
  <article class="card"><h2>Daily tokens</h2>{_columns(token_points, tokens, "Daily tokens")}</article>
  <article class="card"><h2>Daily cache hit ratio (%)</h2>{_columns(hit_points, lambda v: f"{v:.0f}%", "Daily cache hit ratio", scale=100)}</article>
</section>
<section class="grid">
  <article class="card"><h2>Tokens by day</h2>{_bars(daily, 2, True)}</article>
  <article class="card"><h2>Tokens by repo</h2>{_bars(repos, 2, True)}</article>
  <article class="card"><h2>Tokens by model</h2>{_bars(models, 2, True)}</article>
  <article class="card"><h2>Prompts by model</h2>{_bars(models, 1)}</article>
</section>
<section class="grid">
  <article class="card wide"><h2>Repository totals</h2>{_table(["Repository", "Prompts", "Tokens", "Output tokens", "AI units"], repo_table)}</article>
  <article class="card wide"><h2>Model totals</h2>{_table(["Model", "Prompts", "Tokens", "Output tokens", "AI units"], model_table)}</article>
  <article class="card wide"><h2>Tokens per tool</h2><p class="detail">Tokens are the total of the prompts that used the tool, so a prompt that used several tools counts under each.</p>{_table(["Tool", "Calls", "Failures", "Fail rate", "Prompts", "Tokens of those prompts"], tool_rows)}</article>
  <article class="card wide"><h2>Cache waste (top 5)</h2>{_table(["Started (UTC)", "Repository", "Signals", "Rebuilt tokens", "While cache live", "Prompt tokens"], waste_rows)}</article>
  <article class="card wide"><h2>Anomaly alerts</h2>{_table(["Started (UTC)", "Client", "Repository", "Metric", "Value", "Baseline p95", "Ratio"], alert_rows)}</article>
  <article class="card wide"><h2>Failed turns by error type</h2>{_table(["Error type", "Turns", "Tokens"], failed_rows)}</article>
  <article class="card wide"><h2>Recent prompts</h2>{_table(["Started (UTC)", "Client", "Status", "Model", "Latency", "Tools", "Tokens", "AI units"], recent_rows)}</article>
</section>
<footer>Tokens are input + output + cache reads + cache writes. Tool outcomes remain unknown until the assistant records a result.</footer>
</main></body></html>
"""


def write(conn, days=7, output=None):
    if days < 1:
        raise ValueError("days must be at least 1")
    path = Path(output).expanduser() if output else Path(db.home()) / "dashboard.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    content = _render(conn, days, db.now_iso())
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
            temp_path = f.name
            f.write(content)
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, path)
        os.chmod(path, 0o600)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
    return str(path.resolve())
