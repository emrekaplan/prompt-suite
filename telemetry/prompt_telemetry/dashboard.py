import html
import math
import os
import tempfile
from pathlib import Path

from . import db


def _percentile(values, percentile):
    if not values:
        return None
    values = sorted(values)
    index = max(0, math.ceil(percentile * len(values)) - 1)
    return values[index]


def _groups(conn, since, expression, join=""):
    return conn.execute(
        f"""SELECT {expression} AS label, COUNT(*) AS prompts,
                   COALESCE(SUM(p.cost_usd),0.0) AS cost_usd,
                   COALESCE(SUM(p.ai_units),0.0) AS ai_units,
                   SUM(p.input_tokens+p.output_tokens+p.cache_read_tokens+p.cache_write_tokens) AS tokens
            FROM prompts p {join}
            WHERE p.started_at>=? AND p.prompt_id NOT LIKE 'cph:%'
            GROUP BY label ORDER BY label""",
        (since,),
    ).fetchall()


def _money(value):
    return f"${value:.4f}" if value else "$0.0000"


def _number(value):
    return f"{int(value or 0):,}"


def _duration(value):
    return "-" if value is None else f"{value / 1000:.1f}s"


def _bars(rows, value_index, money=False):
    if not rows:
        return '<p class="empty">No telemetry in this period.</p>'
    values = [float(row[value_index] or 0) for row in rows]
    largest = max(values) or 1
    items = []
    for row, value in zip(rows, values):
        label = html.escape(str(row[0] or "(unknown)"))
        display = _money(value) if money else _number(value)
        if money and float(row[3] or 0):
            display += f" / {float(row[3]):.2f} AIU"
        width = 100 * value / largest
        items.append(
            f'<li><div class="bar-label"><span>{label}</span><strong>{display}</strong></div>'
            f'<div class="track"><span style="width:{width:.2f}%"></span></div></li>'
        )
    return f'<ol class="bars">{"".join(items)}</ol>'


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
    since = db.add_seconds(db.now_iso(), -days * 86400)
    summary = conn.execute(
        """SELECT COUNT(*), COALESCE(SUM(p.cost_usd),0.0), COALESCE(SUM(p.ai_units),0.0),
                  SUM(p.input_tokens+p.output_tokens+p.cache_read_tokens+p.cache_write_tokens),
                  SUM(p.cost_incomplete)
           FROM prompts p WHERE p.started_at>=? AND p.prompt_id NOT LIKE 'cph:%'""",
        (since,),
    ).fetchone()
    latencies = [row[0] for row in conn.execute(
        """SELECT latency_ms FROM prompts
           WHERE started_at>=? AND prompt_id NOT LIKE 'cph:%' AND latency_ms IS NOT NULL
           ORDER BY latency_ms""",
        (since,),
    )]
    failures = conn.execute(
        """SELECT COUNT(*) FILTER (WHERE t.status='error'),
                  COUNT(*) FILTER (WHERE t.status IN ('ok','error')), COUNT(*)
           FROM tool_calls t JOIN prompts p ON p.prompt_id=t.prompt_id
           WHERE p.started_at>=? AND p.prompt_id NOT LIKE 'cph:%'""",
        (since,),
    ).fetchone()
    daily = _groups(conn, since, "date(p.started_at,'localtime')")
    repos = _groups(
        conn, since, "COALESCE(s.repo,'(unknown)')",
        "LEFT JOIN sessions s ON s.session_id=p.session_id",
    )
    models = _groups(conn, since, "COALESCE(p.model,'(none)')")
    recent = conn.execute(
        """SELECT substr(p.started_at,1,19), p.client, p.status, COALESCE(p.model,'(none)'),
                  p.latency_ms, p.tool_call_count, p.cost_usd, p.ai_units
           FROM prompts p
           WHERE p.started_at>=? AND p.prompt_id NOT LIKE 'cph:%'
           ORDER BY p.started_at DESC LIMIT 20""",
        (since,),
    ).fetchall()
    recent_rows = [
        [row[0], row[1], row[2], row[3], _duration(row[4]), _number(row[5]),
         _money(row[6]), "-" if row[7] is None else f"{row[7]:.2f}"]
        for row in recent
    ]
    p50, p95 = _percentile(latencies, .5), _percentile(latencies, .95)
    failed, known_tools, tools = failures
    failure_rate = f"{100 * failed / known_tools:.1f}%" if known_tools else "-"
    repo_table = [
        [row[0] or "(unknown)", _number(row[1]), _money(row[2]), f"{row[3]:.2f}", _number(row[4])]
        for row in sorted(repos, key=lambda row: row[2], reverse=True)
    ]
    model_table = [
        [row[0] or "(none)", _number(row[1]), _money(row[2]), f"{row[3]:.2f}", _number(row[4])]
        for row in sorted(models, key=lambda row: row[2], reverse=True)
    ]
    generated = html.escape(generated_at)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Prompt Telemetry Dashboard</title>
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
</style>
</head>
<body><main>
<header><h1>Prompt Telemetry Dashboard</h1><p class="meta">Last {days} days &middot; generated {generated}</p></header>
<section class="cards">
  <div class="card"><div class="metric">Prompts</div><div class="value">{_number(summary[0])}</div></div>
  <div class="card"><div class="metric">Tokens</div><div class="value">{_number(summary[3])}</div></div>
  <div class="card"><div class="metric">API-equivalent</div><div class="value">{_money(summary[1])}</div><div class="detail">{int(summary[4] or 0)} prompts with unpriced calls</div></div>
  <div class="card"><div class="metric">Copilot AI units</div><div class="value">{summary[2]:.2f}</div></div>
  <div class="card"><div class="metric">Latency p50</div><div class="value">{_duration(p50)}</div></div>
  <div class="card"><div class="metric">Latency p95</div><div class="value">{_duration(p95)}</div></div>
  <div class="card"><div class="metric">Tool failure rate</div><div class="value">{failure_rate}</div><div class="detail">{failed} of {known_tools} known outcomes; {tools - known_tools} unknown</div></div>
</section>
<section class="grid">
  <article class="card"><h2>Spend by day</h2>{_bars(daily, 2, True)}</article>
  <article class="card"><h2>Spend by repo</h2>{_bars(repos, 2, True)}</article>
  <article class="card"><h2>Spend by model</h2>{_bars(models, 2, True)}</article>
  <article class="card"><h2>Prompts by model</h2>{_bars(models, 1)}</article>
</section>
<section class="grid">
  <article class="card wide"><h2>Repository totals</h2>{_table(["Repository", "Prompts", "API equiv.", "AI units", "Tokens"], repo_table)}</article>
  <article class="card wide"><h2>Model totals</h2>{_table(["Model", "Prompts", "API equiv.", "AI units", "Tokens"], model_table)}</article>
  <article class="card wide"><h2>Recent prompts</h2>{_table(["Started (UTC)", "Client", "Status", "Model", "Latency", "Tools", "API equiv.", "AI units"], recent_rows)}</article>
</section>
<footer>USD is API-equivalent, not your bill. Tool outcomes remain unknown until the assistant records a result.</footer>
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
