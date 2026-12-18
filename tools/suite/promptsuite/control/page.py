"""Single-page scrollable HTML/CSS/JS renderer for the unified PromptSuite Mission Control."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .. import paths
from ..launcher import localize
from . import data as dashboard_data


def _safe_json_embed(data: Any) -> str:
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _fmt_num(val: int | float | None) -> str:
    if val is None:
        return "-"
    if isinstance(val, float):
        return f"{val:.1f}"
    return f"{int(val):,}"


def _fmt_compact_tokens(val: int | float | None) -> str:
    n = float(val or 0)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return f"{int(n)}"


def _fmt_pct(val: float | None) -> str:
    return "-" if val is None else f"{val:.1f}%"


def _fmt_ms(val: int | None) -> str:
    return "-" if val is None else f"{val / 1000:.1f}s"


def _copy_snippet(snippet_id: str, command_text: str, aria_label: str) -> str:
    eid = html.escape(snippet_id, quote=True)
    alabel = html.escape(aria_label, quote=True)
    cmd = html.escape(command_text)
    return (
        '<div class="copyable">'
        '<span class="copy">'
        f'<button type="button" class="copy-button" command="--copy" commandfor="{eid}" aria-label="{alabel}">'
        '<svg class="ic-copy" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">'
        '<rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/>'
        '<path d="M10.5 5.5V3.5A1.5 1.5 0 0 0 9 2H3.5A1.5 1.5 0 0 0 2 3.5V9a1.5 1.5 0 0 0 1.5 1.5h2"/>'
        "</svg>"
        '<svg class="ic-check" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
        '<path d="M3 8.5l3.2 3.2L13 4.8"/>'
        "</svg>"
        "</button>"
        '<span class="tip" role="status"></span>'
        "</span>"
        f'<pre><code id="{eid}">{cmd}</code></pre>'
        "</div>"
    )


def _initial_chart_svg(daily: list[dict[str, Any]]) -> str:
    if not daily or not any(d["tokens_used"] or d["tokens_saved"] for d in daily):
        return '<p class="empty">No token activity recorded in this window.</p>'
    w, h, top, bottom = 760, 210, 24, 28
    plot = h - top - bottom
    n = len(daily)
    slot = w / n
    pair_w = min(28.0, max(4.0, slot * 0.72))
    bw = max(2.0, (pair_w - 2.0) / 2.0)
    peak = max(max(d["tokens_used"], d["tokens_saved"]) for d in daily) or 1
    peak_i = max(range(n), key=lambda i: max(daily[i]["tokens_used"], daily[i]["tokens_saved"]))
    marks: list[str] = []
    labels: list[str] = []
    for i, item in enumerate(daily):
        gx = i * slot + (slot - pair_w) / 2
        used = item["tokens_used"]
        saved = item["tokens_saved"]
        uh = plot * used / peak
        sh = plot * saved / peak
        tip = html.escape(
            f"{item['day']}: {_fmt_compact_tokens(used)} used, {_fmt_compact_tokens(saved)} saved"
        )
        u_rect = (
            f'<rect x="{gx:.1f}" y="{top + plot - uh:.1f}" width="{bw:.1f}" '
            f'height="{uh:.1f}" rx="2" class="col-used"/>'
            if uh > 0
            else ""
        )
        s_rect = (
            f'<rect x="{gx + bw + 2:.1f}" y="{top + plot - sh:.1f}" width="{bw:.1f}" '
            f'height="{sh:.1f}" rx="2" class="col-saved"/>'
            if sh > 0
            else ""
        )
        marks.append(
            f'<g><title>{tip}</title>'
            f'<rect x="{i * slot:.1f}" y="{top}" width="{slot:.1f}" height="{plot}" fill="transparent"/>'
            f"{u_rect}{s_rect}</g>"
        )
        if i == peak_i:
            pv = max(used, saved)
            py = top + plot - (plot * pv / peak) - 6
            labels.append(
                f'<text x="{gx + pair_w / 2:.1f}" y="{max(12.0, py):.1f}" text-anchor="middle">'
                f"{html.escape(_fmt_compact_tokens(pv))}</text>"
            )
    step = max(1, (n + 6) // 7)
    for i in range(0, n, step):
        labels.append(
            f'<text x="{i * slot + slot / 2:.1f}" y="{h - 6}" text-anchor="middle" class="tick">'
            f"{html.escape(daily[i]['day'][5:])}</text>"
        )
    return (
        f'<svg id="daily-chart" class="chart" viewBox="0 0 {w} {h}" role="img" '
        f'aria-label="Daily tokens used versus tokens saved">'
        f'<line x1="0" x2="{w}" y1="{top + plot}" y2="{top + plot}" class="axis"/>'
        f'{"".join(marks)}{"".join(labels)}</svg>'
    )


def _tool_card(tool: str, info: dict[str, Any]) -> str:
    titles = {
        "telemetry": "PromptSuite Telemetry",
        "compact": "PromptSuite Compact",
        "library": "PromptSuite Library",
        "shield": "PromptSuite Shield",
        "estimate": "PromptSuite Estimate",
        "flightlog": "PromptSuite Flightlog",
    }
    title = titles[tool]
    ver = f"v{info['version']}" if info.get("version") else "—"
    installed = bool(info.get("installed"))
    setup_cmd: str | None = None
    badge_cls = "ok"
    badge_text = "Active"

    if tool == "telemetry":
        detail = (
            f"Recording: {'on' if info['enabled'] else 'off'} · "
            f"Claude hooks: {info['hooks']['claude_code']['status']}"
        )
        if not installed:
            badge_cls, badge_text = "miss", "Not Installed"
            setup_cmd = localize("python -m promptsuite install --only telemetry && python -m promptsuite init --apply --only telemetry")
        elif not info["enabled"]:
            badge_cls, badge_text = "warn", "Installed (Off)"
            setup_cmd = localize("python -m promptsuite_telemetry on")
    elif tool == "compact":
        detail = (
            f"Compaction: {'on' if info['enabled'] else 'off'} ({info['preset']}) · "
            f"Guard: {'on' if info['guard_enabled'] else 'off'}"
        )
        if not installed:
            badge_cls, badge_text = "miss", "Not Installed"
            setup_cmd = localize("python -m promptsuite install --only compact && python -m promptsuite init --apply --only compact")
        elif not info["enabled"]:
            badge_cls, badge_text = "warn", "Installed (Off)"
            setup_cmd = localize("python -m promptsuite_compact on")
    elif tool == "shield":
        detail = (
            f"Shield: {'on' if info['enabled'] else 'off'} ({info['preset']}, {info['tool_action']}) · "
            f"Events: {info['events_count']}"
        )
        if not installed:
            badge_cls, badge_text = "miss", "Not Installed"
            setup_cmd = localize("python -m promptsuite install --only shield && python -m promptsuite init --apply --only shield")
        elif not info["enabled"]:
            badge_cls, badge_text = "warn", "Installed (Off)"
            setup_cmd = localize("python -m promptsuite_shield on")
    elif tool == "estimate":
        detail = (
            f"Advisories: {'on' if info['enabled'] else 'off'} ({info['preset']}, {info['advisory']}) · "
            f"Estimates: {info['estimates_count']}"
        )
        if not installed:
            badge_cls, badge_text = "miss", "Not Installed"
            setup_cmd = localize("python -m promptsuite install --only estimate && python -m promptsuite init --apply --only estimate")
        elif not info["enabled"]:
            badge_cls, badge_text = "warn", "Installed (Off)"
            setup_cmd = localize("python -m promptsuite_estimate on")
    elif tool == "flightlog":
        detail = (
            f"Recording: {'on' if info['enabled'] else 'off'} ({info['preset']}) · "
            f"Events: {info['events_count']}"
        )
        if not installed:
            badge_cls, badge_text = "miss", "Not Installed"
            setup_cmd = localize("python -m promptsuite install --only flightlog && python -m promptsuite init --apply --only flightlog")
        elif not info["enabled"]:
            badge_cls, badge_text = "warn", "Installed (Off)"
            setup_cmd = localize("python -m promptsuite_flightlog on")
    else:
        total_tpl = info["user_templates"] + info["project_templates"]
        detail = f"Custom: {total_tpl} · Synced: {info['synced_total']} (missing: {info['missing_synced']})"
        if not installed:
            badge_cls, badge_text = "miss", "Not Installed"
            setup_cmd = localize("python -m promptsuite install --only library && python -m promptsuite_library sync --apply")
        elif info["missing_synced"] > 0 or info["synced_total"] == 0:
            badge_cls, badge_text = "warn", "Needs Sync"
            setup_cmd = localize("python -m promptsuite_library sync --apply")

    remediation = (
        _copy_snippet(f"fix-{tool}", setup_cmd, f"Copy {title} setup command")
        if setup_cmd
        else ""
    )
    return (
        f'<article class="card mod-card" data-tool="{tool}">'
        f'<div class="mod-head"><h3>{html.escape(title)}</h3>'
        f'<span class="badge {badge_cls}">{html.escape(badge_text)}</span></div>'
        f'<p class="detail">{html.escape(ver)} · {html.escape(detail)}</p>'
        f"{remediation}</article>"
    )


def _sortable_table(
    table_id: str,
    caption: str,
    columns: list[tuple[str, str, bool]],  # (label, "text"|"number", sortable)
    rows: list[list[tuple[str, str | int | float]]],
) -> str:
    cap_id = f"{table_id}-cap"
    status_id = f"{table_id}-status"
    ths = []
    for label, dtype, sortable in columns:
        if sortable:
            ths.append(
                f'<th scope="col" data-type="{dtype}">'
                f'<button type="button" command="--sort" commandfor="{table_id}" aria-description="Sortable">'
                f'{html.escape(label)}<span class="sort-ic" aria-hidden="true"></span>'
                "</button></th>"
            )
        else:
            ths.append(f'<th scope="col">{html.escape(label)}</th>')

    trs = []
    for row in rows:
        cells = []
        for idx, (display, raw_val) in enumerate(row):
            tag = "th" if idx == 0 else "td"
            scope_attr = ' scope="row"' if idx == 0 else ""
            dv = html.escape(str(raw_val), quote=True)
            cells.append(f'<{tag}{scope_attr} data-value="{dv}">{html.escape(display)}</{tag}>')
        trs.append(f'<tr>{"".join(cells)}</tr>')
    if not trs:
        trs.append(f'<tr class="empty-row"><td colspan="{len(columns)}">No records in this window.</td></tr>')

    return (
        f'<div tabindex="0" role="region" aria-labelledby="{cap_id}" class="table-wrapper">'
        f'<div class="sr-only" role="status" id="{status_id}"></div>'
        f'<table id="{table_id}">'
        f'<caption id="{cap_id}">{html.escape(caption)}</caption>'
        f'<thead><tr>{"".join(ths)}</tr></thead>'
        f'<tbody>{"".join(trs)}</tbody>'
        "</table></div>"
    )


_CSS = """
:root {
  color-scheme: light dark;
  --bg: light-dark(#f6f8fc, #0d1117);
  --card: light-dark(#ffffff, #151b23);
  --card-2: light-dark(#f0f4fa, #1c2430);
  --ink: light-dark(#172033, #e6edf3);
  --muted: light-dark(#5b667a, #94a0b2);
  --line: light-dark(#d8e0ec, #2c3543);
  --accent: light-dark(#5658e8, #8c95ff);
  --good: light-dark(#0c7c48, #3fb97a);
  --warn: light-dark(#9a6700, #d29922);
  --miss: light-dark(#b42318, #f85149);
  --focus: light-dark(#4346d9, #a5b4fc);
  &:has(> head > meta[name="color-scheme"][content="dark"]) { color-scheme: dark; }
  &:has(> head > meta[name="color-scheme"][content="light"]) { color-scheme: light; }
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font: 14px/1.5 system-ui, -apple-system, Segoe UI, sans-serif;
}
main {
  width: min(1240px, calc(100% - 32px));
  margin: 0 auto;
  padding: 28px 0 64px;
}
a { color: var(--accent); }
button, select, input {
  font: inherit;
  color: inherit;
}
:focus-visible {
  outline: 2px solid var(--focus);
  outline-offset: 2px;
}
.topbar {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: flex-end;
  gap: 16px;
  margin-bottom: 20px;
}
h1 { margin: 0; font-size: clamp(24px, 3vw, 34px); letter-spacing: -0.02em; }
h2 { margin: 0 0 12px; font-size: 17px; }
h3 { margin: 0; font-size: 15px; }
.meta { margin: 4px 0 0; color: var(--muted); font-size: 13px; }
.controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.ctrl-group {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 5px 10px;
  min-block-size: 36px;
}
.ctrl-group select, .ctrl-group input[type="search"] {
  border: 0;
  background: transparent;
  outline: none;
  min-inline-size: 110px;
}
.btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-inline-size: 36px;
  min-block-size: 36px;
  padding: 6px 12px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 8px;
  cursor: pointer;
}
.btn:hover { background: var(--card-2); }
.theme-opt-dark { display: none; }
.theme-opt-light { display: inline-flex; align-items: center; gap: 6px; }
@media (prefers-color-scheme: dark) {
  :root:not(:has(> head > meta[name="color-scheme"][content="light"])) .theme-opt-dark { display: inline-flex; align-items: center; gap: 6px; }
  :root:not(:has(> head > meta[name="color-scheme"][content="light"])) .theme-opt-light { display: none; }
}
:root:has(> head > meta[name="color-scheme"][content="dark"]) .theme-opt-dark { display: inline-flex; align-items: center; gap: 6px; }
:root:has(> head > meta[name="color-scheme"][content="dark"]) .theme-opt-light { display: none; }

.grid-4 { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); margin-bottom: 16px; }
.grid-kpis { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); margin-bottom: 16px; }
.grid-2 { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); margin: 16px 0; }
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 18px;
}
.mod-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; }
.badge {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid currentColor;
}
.badge.ok { color: var(--good); }
.badge.warn { color: var(--warn); }
.badge.miss { color: var(--miss); }
.metric { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; }
.value { font-size: 26px; font-weight: 700; margin-top: 4px; }
.detail { color: var(--muted); font-size: 12px; margin: 4px 0 0; }
.legend { display: flex; gap: 16px; font-size: 12px; color: var(--muted); margin-bottom: 8px; }
.swatch { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; vertical-align: middle; }
.swatch.used { background: var(--accent); }
.swatch.saved { background: var(--good); }
.chart { width: 100%; height: auto; display: block; }
.chart .col-used { fill: var(--accent); }
.chart .col-saved { fill: var(--good); }
.chart .axis { stroke: var(--line); stroke-width: 1; }
.chart text { fill: var(--ink); font-size: 11px; }
.chart .tick { fill: var(--muted); }
.chart g:hover .col-used, .chart g:hover .col-saved { opacity: 0.82; }
.kv-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; margin: 10px 0 12px; }
.kv { background: var(--card-2); padding: 8px 10px; border-radius: 8px; }
.kv .k { font-size: 11px; color: var(--muted); }
.kv .v { font-size: 16px; font-weight: 600; }
.bars { list-style: none; margin: 10px 0 0; padding: 0; }
.bars li + li { margin-top: 8px; }
.bar-label { display: flex; justify-content: space-between; font-size: 12px; gap: 8px; }
.track { height: 7px; margin-top: 4px; background: var(--line); border-radius: 4px; overflow: hidden; display: flex; }
.track span { display: block; height: 100%; background: var(--accent); }
.track span.saved { background: var(--good); }
.tags { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.tag { font-size: 11px; background: var(--card-2); border: 1px solid var(--line); border-radius: 6px; padding: 2px 7px; }
.hints { margin-top: 12px; display: flex; flex-direction: column; gap: 8px; }
.copyable { display: flex; align-items: start; gap: 8px; background: var(--card-2); border: 1px solid var(--line); border-radius: 8px; padding: 6px 8px; margin-top: 8px; }
.copyable pre { margin: 0; overflow-x: auto; flex: 1; font-size: 12px; line-height: 1.45; }
.copyable code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.copy { position: relative; flex: none; order: 1; }
.copy-button {
  display: inline-flex; align-items: center; justify-content: center;
  min-inline-size: 24px; min-block-size: 24px;
  padding: 4px; border-radius: 6px;
  background: var(--card); border: 1px solid var(--line); cursor: pointer;
}
.copy-button .ic-check { display: none; color: var(--good); }
.copy-button[data-copied] .ic-copy { display: none; }
.copy-button[data-copied] .ic-check { display: block; }
.copy-button[data-failed] { border-color: var(--miss); color: var(--miss); }
.tip {
  position: absolute; inset-block-end: calc(100% + 4px); inset-inline-end: 0;
  background: var(--ink); color: var(--bg); font-size: 11px; padding: 2px 6px; border-radius: 4px;
  white-space: nowrap; pointer-events: none; opacity: 0; transition: opacity 0.15s;
}
.copy-button[data-copied] + .tip, .copy-button[data-failed] + .tip { opacity: 1; }
@media (hover: hover) {
  .copyable { display: block; position: relative; }
  .copyable pre { padding-inline-end: 34px; }
  .copyable .copy { position: absolute; inset-block-start: 6px; inset-inline-end: 6px; }
  .copyable .copy-button { opacity: 0.72; transition: opacity 0.15s; }
  .copyable:hover .copy-button, .copyable:focus-within .copy-button,
  .copyable .copy-button:focus-visible, .copyable .copy-button[data-copied],
  .copyable .copy-button[data-failed] { opacity: 1; }
}
.table-wrapper {
  overflow: auto;
  max-inline-size: 100%;
  max-block-size: 420px;
  container-type: inline-size;
  border: 1px solid var(--line);
  border-radius: 10px;
}
table { width: 100%; border-collapse: separate; border-spacing: 0; min-inline-size: 480px; }
caption { text-align: left; font-weight: 600; font-size: 15px; padding: 12px 12px 8px; }
th, td { padding: 9px 12px; text-align: left; border-bottom: 1px solid var(--line); white-space: nowrap; }
thead th { position: sticky; inset-block-start: 0; background: var(--card-2); z-index: 2; font-size: 12px; color: var(--muted); }
thead th:has(> button) { padding: 0; }
thead th button {
  width: 100%; min-block-size: 32px; padding: 8px 12px;
  background: transparent; border: 0; cursor: pointer; text-align: left;
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
}
tbody th { position: sticky; inset-inline-start: 0; background: var(--card); z-index: 1; font-weight: 600; }
.sort-ic::after { content: "↕"; opacity: 0.35; font-size: 11px; }
th[aria-sort="ascending"] .sort-ic::after { content: "↑"; opacity: 1; color: var(--accent); }
th[aria-sort="descending"] .sort-ic::after { content: "↓"; opacity: 1; color: var(--accent); }
.sr-only {
  position: absolute; width: 1px; height: 1px; overflow: hidden;
  clip-path: inset(50%); white-space: nowrap;
}
.empty { color: var(--muted); margin: 8px 0; }
footer { color: var(--muted); font-size: 12px; margin-top: 24px; }
@media (prefers-reduced-motion: reduce) {
  .copy-button, .tip { transition: none; }
}
"""


_JS = r"""
document.querySelectorAll("[data-w]").forEach(function(e){e.style.width=e.getAttribute("data-w")+"%"});
(() => {
  const dataEl = document.getElementById('suite-data');
  if (!dataEl) return;
  let state = JSON.parse(dataEl.textContent || '{}');
  let activeDays = String(state.default_days || 7);
  let activeRepo = '__ALL__';
  let activeQuery = '';

  // --- Theme toggle (two-state: system default vs opposite) ---
  const THEME_KEY = 'ps-theme';
  const meta = document.querySelector('meta[name="color-scheme"]');
  const themeBtn = document.getElementById('theme-toggle');
  const systemScheme = () => matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  const renderedScheme = () => {
    const c = meta?.getAttribute('content');
    return (c === 'dark' || c === 'light') ? c : systemScheme();
  };
  if (themeBtn && meta) {
    themeBtn.addEventListener('click', () => {
      const target = renderedScheme() === 'dark' ? 'light' : 'dark';
      if (target === systemScheme()) {
        try { localStorage.removeItem(THEME_KEY); } catch {}
        meta.content = 'light dark';
      } else {
        try { localStorage.setItem(THEME_KEY, target); } catch {}
        meta.content = target;
      }
    });
    window.addEventListener('storage', (e) => {
      if (e.key === THEME_KEY) {
        meta.content = (e.newValue === 'light' || e.newValue === 'dark') ? e.newValue : 'light dark';
      }
    });
  }

  // --- Accessible copy buttons with invoker command + fallback ---
  const copyTimers = new WeakMap();
  let lastCopyMsg = '';
  function legacyCopy(text) {
    const prev = document.activeElement;
    const field = Object.assign(document.createElement('textarea'), { value: text });
    field.setAttribute('readonly', '');
    field.style.cssText = 'position:fixed;inset-block-start:0;opacity:0';
    document.body.append(field);
    field.select();
    try { return document.execCommand('copy'); }
    finally {
      field.remove();
      prev?.focus({ preventScroll: true });
    }
  }
  function reportCopy(button, ok) {
    const tip = button.nextElementSibling;
    if (!tip) return;
    clearTimeout(copyTimers.get(button));
    button.removeAttribute('data-copied');
    button.removeAttribute('data-failed');
    let msg = ok ? 'Copied' : 'Copy failed';
    if (msg === lastCopyMsg) msg += '\u00A0';
    lastCopyMsg = msg;
    tip.textContent = '';
    void button.offsetWidth;
    button.setAttribute(ok ? 'data-copied' : 'data-failed', '');
    requestAnimationFrame(() => { tip.textContent = msg; });
    copyTimers.set(button, setTimeout(() => {
      button.removeAttribute('data-copied');
      button.removeAttribute('data-failed');
      tip.textContent = '';
    }, 2000));
  }
  async function runCopy(button, target) {
    const text = target.matches('input, textarea') ? target.value : target.innerText.trim();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      reportCopy(button, true);
    } catch {
      try {
        if (!legacyCopy(text)) throw new Error('failed');
        reportCopy(button, true);
      } catch {
        reportCopy(button, false);
      }
    }
  }
  document.addEventListener('command', (e) => {
    if (e.command && e.command.startsWith('--copy') && e.target) {
      runCopy(e.source, e.target);
    }
  }, true);
  if (!('CommandEvent' in window)) {
    document.addEventListener('click', (e) => {
      if (e.defaultPrevented) return;
      const btn = e.target.closest('button[command^="--copy"]');
      if (!btn) return;
      const target = document.getElementById(btn.getAttribute('commandfor') || '');
      if (target) runCopy(btn, target);
    });
  }

  // --- Accessible sortable tables ---
  const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
  function sortTable(button) {
    const th = button.closest('th');
    const table = th?.closest('table');
    const tbody = table?.tBodies[0];
    if (!th || !table || !tbody) return;
    const dir = th.getAttribute('aria-sort') === 'ascending' ? 'descending' : 'ascending';
    for (const h of table.tHead.rows[0].cells) h.removeAttribute('aria-sort');
    th.setAttribute('aria-sort', dir);
    const idx = th.cellIndex;
    const dtype = th.dataset.type || 'text';
    const factor = dir === 'ascending' ? 1 : -1;
    const rows = [...tbody.rows].filter((r) => !r.classList.contains('empty-row'));
    const val = (r) => r.cells[idx]?.dataset.value ?? r.cells[idx]?.textContent.trim() ?? '';
    rows.sort((a, b) => {
      const av = val(a), bv = val(b);
      return factor * (dtype === 'number' ? Number(av) - Number(bv) : collator.compare(av, bv));
    });
    const reorder = () => {
      for (const r of rows) {
        if (typeof tbody.moveBefore === 'function') tbody.moveBefore(r, null);
        else tbody.appendChild(r);
      }
    };
    if (typeof table.startViewTransition === 'function' && rows.length <= 200) {
      table.startViewTransition(reorder);
    } else {
      reorder();
    }
    const status = document.getElementById(table.id + '-status');
    if (status) status.textContent = `Sorted by ${button.textContent.trim()}, ${dir}, ${rows.length} rows`;
  }
  for (const tbl of document.querySelectorAll('table')) {
    tbl.addEventListener('command', (e) => {
      if (e.command === '--sort') sortTable(e.source);
    });
    if (!('commandForElement' in HTMLButtonElement.prototype)) {
      for (const b of tbl.tHead.querySelectorAll('button[command="--sort"]')) {
        b.addEventListener('click', () => sortTable(b));
      }
    }
  }

  // --- Helpers for safe DOM rendering on window switch / live reload ---
  const fmtInt = (n) => Math.round(Number(n || 0)).toLocaleString();
  const fmtTok = (n) => {
    const v = Number(n || 0);
    if (v >= 1e6) return (v / 1e6).toFixed(2) + 'M';
    if (v >= 1e3) return (v / 1e3).toFixed(1) + 'k';
    return String(Math.round(v));
  };
  const fmtPct = (v) => (v === null || v === undefined) ? '-' : Number(v).toFixed(1) + '%';
  const fmtMs = (v) => (v === null || v === undefined) ? '-' : (Number(v) / 1000).toFixed(1) + 's';

  function setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  function buildChart(daily) {
    const host = document.getElementById('daily-chart-host');
    if (!host) return;
    host.textContent = '';
    if (!daily.length || !daily.some((d) => d.tokens_used || d.tokens_saved)) {
      const p = document.createElement('p');
      p.className = 'empty';
      p.textContent = 'No token activity recorded in this window.';
      host.appendChild(p);
      return;
    }
    const ns = 'http://www.w3.org/2000/svg';
    const w = 760, h = 210, top = 24, bottom = 28, plot = h - top - bottom;
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('id', 'daily-chart');
    svg.setAttribute('class', 'chart');
    svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', 'Daily tokens used versus tokens saved');
    const axis = document.createElementNS(ns, 'line');
    axis.setAttribute('x1', '0'); axis.setAttribute('x2', String(w));
    axis.setAttribute('y1', String(top + plot)); axis.setAttribute('y2', String(top + plot));
    axis.setAttribute('class', 'axis');
    svg.appendChild(axis);

    const n = daily.length, slot = w / n;
    const pairW = Math.min(28, Math.max(4, slot * 0.72));
    const bw = Math.max(2, (pairW - 2) / 2);
    let peak = 1, peakI = 0;
    daily.forEach((d, idx) => {
      const m = Math.max(d.tokens_used, d.tokens_saved);
      if (m > peak) { peak = m; peakI = idx; }
    });
    daily.forEach((d, i) => {
      const gx = i * slot + (slot - pairW) / 2;
      const g = document.createElementNS(ns, 'g');
      const title = document.createElementNS(ns, 'title');
      title.textContent = `${d.day}: ${fmtTok(d.tokens_used)} used, ${fmtTok(d.tokens_saved)} saved`;
      g.appendChild(title);
      const hit = document.createElementNS(ns, 'rect');
      hit.setAttribute('x', (i * slot).toFixed(1)); hit.setAttribute('y', String(top));
      hit.setAttribute('width', slot.toFixed(1)); hit.setAttribute('height', String(plot));
      hit.setAttribute('fill', 'transparent');
      g.appendChild(hit);
      if (d.tokens_used > 0) {
        const uh = plot * d.tokens_used / peak;
        const r = document.createElementNS(ns, 'rect');
        r.setAttribute('x', gx.toFixed(1)); r.setAttribute('y', (top + plot - uh).toFixed(1));
        r.setAttribute('width', bw.toFixed(1)); r.setAttribute('height', uh.toFixed(1));
        r.setAttribute('rx', '2'); r.setAttribute('class', 'col-used');
        g.appendChild(r);
      }
      if (d.tokens_saved > 0) {
        const sh = plot * d.tokens_saved / peak;
        const r = document.createElementNS(ns, 'rect');
        r.setAttribute('x', (gx + bw + 2).toFixed(1)); r.setAttribute('y', (top + plot - sh).toFixed(1));
        r.setAttribute('width', bw.toFixed(1)); r.setAttribute('height', sh.toFixed(1));
        r.setAttribute('rx', '2'); r.setAttribute('class', 'col-saved');
        g.appendChild(r);
      }
      svg.appendChild(g);
      if (i === peakI) {
        const pv = Math.max(d.tokens_used, d.tokens_saved);
        const py = Math.max(12, top + plot - (plot * pv / peak) - 6);
        const lbl = document.createElementNS(ns, 'text');
        lbl.setAttribute('x', (gx + pairW / 2).toFixed(1));
        lbl.setAttribute('y', py.toFixed(1));
        lbl.setAttribute('text-anchor', 'middle');
        lbl.textContent = fmtTok(pv);
        svg.appendChild(lbl);
      }
    });
    const step = Math.max(1, Math.ceil(n / 7));
    for (let i = 0; i < n; i += step) {
      const tk = document.createElementNS(ns, 'text');
      tk.setAttribute('x', (i * slot + slot / 2).toFixed(1));
      tk.setAttribute('y', String(h - 6));
      tk.setAttribute('text-anchor', 'middle');
      tk.setAttribute('class', 'tick');
      tk.textContent = daily[i].day.slice(5);
      svg.appendChild(tk);
    }
    host.appendChild(svg);
  }

  function fillTable(tableId, rows) {
    const tbody = document.querySelector(`#${tableId} tbody`);
    if (!tbody) return;
    tbody.textContent = '';
    if (!rows.length) {
      const colSpan = document.querySelectorAll(`#${tableId} thead th`).length || 1;
      const tr = document.createElement('tr');
      tr.className = 'empty-row';
      const td = document.createElement('td');
      td.colSpan = colSpan;
      td.textContent = 'No matching records in this window.';
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }
    for (const cells of rows) {
      const tr = document.createElement('tr');
      cells.forEach(([display, raw], idx) => {
        const cell = document.createElement(idx === 0 ? 'th' : 'td');
        if (idx === 0) cell.setAttribute('scope', 'row');
        cell.dataset.value = String(raw);
        cell.textContent = display;
        tr.appendChild(cell);
      });
      tbody.appendChild(tr);
    }
  }

  function applyFilter() {
    const win = (state.windows || {})[activeDays];
    if (!win) return;
    const q = activeQuery.trim().toLowerCase();
    const repoRows = (win.repos || []).filter((r) => {
      if (activeRepo !== '__ALL__' && r.repo !== activeRepo) return false;
      return !q || r.repo.toLowerCase().includes(q);
    }).map((r) => [
      [r.repo, r.repo],
      [fmtInt(r.prompts), r.prompts],
      [fmtTok(r.tokens_used), r.tokens_used],
      [fmtInt(r.compact_runs), r.compact_runs],
      [fmtTok(r.tokens_saved), r.tokens_saved],
      [fmtPct(r.reduction_pct), r.reduction_pct ?? -1],
    ]);
    fillTable('repos-table', repoRows);

    const modelRows = ((win.telemetry || {}).models || []).filter((m) =>
      !q || m.model.toLowerCase().includes(q)
    ).map((m) => [
      [m.model, m.model],
      [fmtInt(m.prompts), m.prompts],
      [fmtTok(m.tokens_used), m.tokens_used],
      [fmtTok(m.output_tokens), m.output_tokens],
    ]);
    fillTable('models-table', modelRows);

    const cmdRows = ((win.compact || {}).commands || []).filter((c) =>
      !q || c.command.toLowerCase().includes(q)
    ).map((c) => [
      [c.command, c.command],
      [fmtInt(c.runs), c.runs],
      [fmtTok(c.tokens_in), c.tokens_in],
      [fmtTok(c.tokens_saved), c.tokens_saved],
      [fmtPct(c.pct_saved), c.pct_saved],
    ]);
    fillTable('commands-table', cmdRows);
  }

  function renderWindow() {
    const win = (state.windows || {})[activeDays];
    if (!win) return;
    const k = win.kpis || {};
    const t = win.telemetry || {};
    const c = win.compact || {};
    const e = win.estimate || {};
    const fl = win.flightlog || {};

    setText('kpi-used', fmtTok(k.tokens_used));
    setText('kpi-saved', fmtTok(k.tokens_saved));
    setText('kpi-reduction', fmtPct(k.effective_reduction_pct));
    setText('kpi-cache', fmtPct(k.cache_hit_pct));
    setText('kpi-tools', `${k.active_tools}/${k.total_tools}`);

    setText('tel-prompts', fmtInt(t.prompts));
    setText('tel-out', fmtTok(t.output_tokens));
    setText('tel-p50', fmtMs(t.latency_p50_ms));
    setText('tel-p95', fmtMs(t.latency_p95_ms));
    setText('tel-fail', fmtPct(t.tool_failure_pct));
    setText('tel-errors', fmtInt(t.failed_turns));

    setText('cmp-runs', fmtInt(c.runs));
    setText('cmp-saved', fmtTok(c.tokens_saved));
    setText('cmp-pct', fmtPct(c.reduction_pct));
    setText('cmp-raw', fmtInt(c.raw_failures));

    setText('est-n', fmtInt(e.estimates));
    setText('est-done', fmtInt(e.completed));
    setText('est-turn', fmtTok(e.avg_turn_tokens));
    setText('est-err', fmtPct(e.mean_abs_err_pct));
    setText('est-warned', fmtInt(e.warned));

    setText('fl-events', fmtInt(fl.events));
    setText('fl-flights', fmtInt(fl.flights));
    setText('fl-pinned', fmtInt(fl.pinned_flights));
    setText('fl-errors', fmtInt(fl.errors));

    const repoSel = document.getElementById('repo-select');
    if (repoSel) {
      const prev = activeRepo;
      repoSel.textContent = '';
      const allOpt = document.createElement('option');
      allOpt.value = '__ALL__';
      allOpt.textContent = 'All repositories';
      repoSel.appendChild(allOpt);
      for (const item of win.repos || []) {
        const opt = document.createElement('option');
        opt.value = item.repo;
        opt.textContent = item.repo;
        repoSel.appendChild(opt);
      }
      repoSel.value = [...repoSel.options].some((o) => o.value === prev) ? prev : '__ALL__';
      activeRepo = repoSel.value;
    }

    buildChart(win.daily || []);
    applyFilter();
  }

  const rangeSel = document.getElementById('range-select');
  const repoSel = document.getElementById('repo-select');
  const searchEl = document.getElementById('search-input');
  rangeSel?.addEventListener('change', async () => {
    activeDays = rangeSel.value;
    if (!state.windows?.[activeDays] && state.serve_mode) {
      await fetchWindow(activeDays);
    }
    renderWindow();
  });
  repoSel?.addEventListener('change', () => {
    activeRepo = repoSel.value;
    applyFilter();
  });
  searchEl?.addEventListener('input', () => {
    activeQuery = searchEl.value;
    applyFilter();
  });

  async function fetchWindow(days) {
    try {
      const res = await fetch(`/api/data?days=${encodeURIComponent(days)}`, { cache: 'no-store' });
      if (!res.ok) return;
      const fresh = await res.json();
      state = fresh;
      setText('meta-line', `v${fresh.suite_version} · live · updated ${fresh.generated_at}`);
      renderWindow();
    } catch {}
  }

  const refreshBtn = document.getElementById('refresh-btn');
  const autoToggle = document.getElementById('auto-refresh-toggle');
  let timerId = null;
  refreshBtn?.addEventListener('click', () => { fetchWindow(activeDays); });
  autoToggle?.addEventListener('change', () => {
    if (timerId) { clearInterval(timerId); timerId = null; }
    if (autoToggle.checked) {
      timerId = setInterval(() => { fetchWindow(activeDays); }, 15000);
    }
  });
})();
"""


def _render_budgets(budgets: list[dict[str, Any]]) -> str:
    if not budgets:
        return localize('<p class="detail">No token budgets set (configure with <code>python -m promptsuite_telemetry budget set</code>).</p>')
    items = []
    for b in budgets[:4]:
        w = min(100.0, float(b["pct"]))
        items.append(
            f'<li><div class="bar-label"><span>{html.escape(b["scope"])} ({html.escape(b["period"])})</span>'
            f'<strong>{_fmt_compact_tokens(b["used"])} / {_fmt_compact_tokens(b["limit"])} ({b["pct"]:.1f}%)</strong></div>'
            f'<div class="track"><span data-w="{w:.1f}"></span></div></li>'
        )
    return f'<ol class="bars">{"".join(items)}</ol>'


def _render_compact_surfaces(cmp_data: dict[str, Any]) -> str:
    surfaces = cmp_data.get("surfaces", {})
    if not surfaces:
        return '<p class="empty">No compaction runs recorded in this window.</p>'
    peak = max((s["tokens_saved"] for s in surfaces.values()), default=1) or 1
    items = []
    for name, s in surfaces.items():
        w = 100.0 * s["tokens_saved"] / peak
        items.append(
            f'<li><div class="bar-label"><span>{html.escape(name)} ({_fmt_num(s["runs"])} runs)</span>'
            f'<strong>{_fmt_compact_tokens(s["tokens_saved"])} saved ({s["pct_saved"]:.1f}%)</strong></div>'
            f'<div class="track"><span class="saved" data-w="{w:.1f}"></span></div></li>'
        )
    return f'<ol class="bars">{"".join(items)}</ol>'


def _render_shield_rules(sh_data: dict[str, Any]) -> str:
    top_rules = sh_data.get("top_rules", [])
    if not top_rules:
        return '<p class="empty">No PromptSuite Shield events recorded in this window.</p>'
    peak = max((r["count"] for r in top_rules), default=1) or 1
    items = []
    for r in top_rules[:6]:
        w = 100.0 * r["count"] / peak
        items.append(
            f'<li><div class="bar-label"><span>{html.escape(str(r["rule_id"]))} '
            f'({html.escape(str(r["category"]))})</span>'
            f'<strong>{_fmt_num(r["count"])} hits</strong></div>'
            f'<div class="track"><span data-w="{w:.1f}"></span></div></li>'
        )
    return f'<ol class="bars">{"".join(items)}</ol>'


def _render_estimate_tasks(est_data: dict[str, Any]) -> str:
    by_task = est_data.get("by_task", {})
    if not by_task:
        return '<p class="empty">No PromptSuite Estimate predictions recorded in this window.</p>'
    peak = max(by_task.values()) or 1
    items = []
    for name, n in list(by_task.items())[:6]:
        w = 100.0 * n / peak
        items.append(
            f'<li><div class="bar-label"><span>{html.escape(str(name))}</span>'
            f'<strong>{_fmt_num(n)} turns</strong></div>'
            f'<div class="track"><span data-w="{w:.1f}"></span></div></li>'
        )
    return f'<ol class="bars">{"".join(items)}</ol>'


def _render_flightlog_kinds(fl_data: dict[str, Any]) -> str:
    by_kind = fl_data.get("by_kind", {})
    if not by_kind:
        return '<p class="empty">No PromptSuite Flightlog events recorded in this window.</p>'
    peak = max(by_kind.values()) or 1
    items = []
    for name, n in list(by_kind.items())[:6]:
        w = 100.0 * n / peak
        items.append(
            f'<li><div class="bar-label"><span>{html.escape(str(name))}</span>'
            f'<strong>{_fmt_num(n)} events</strong></div>'
            f'<div class="track"><span data-w="{w:.1f}"></span></div></li>'
        )
    return f'<ol class="bars">{"".join(items)}</ol>'


def render_html(
    payload: dict[str, Any],
    *,
    serve_mode: bool = False,
    nonce: str | None = None,
    control_html: str = "",
    control_js: str = "",
) -> str:
    """Render the self-contained single-page scrollable PromptSuite Mission Control HTML."""
    days = int(payload.get("default_days", 7))
    win = payload["windows"][str(days)]
    k = win["kpis"]
    tel = win["telemetry"]
    cmp_data = win["compact"]
    sh_data = win.get(
        "shield",
        {
            "events": 0,
            "preset": "balanced",
            "tool_action": "ask",
            "by_action": {"block": 0, "ask": 0, "deny": 0, "override": 0},
            "top_rules": [],
        },
    )
    est_data = win.get(
        "estimate",
        {"estimates": 0, "completed": 0, "warned": 0, "avg_turn_tokens": None, "mean_abs_err_pct": None, "by_task": {}},
    )
    fl_data = win.get(
        "flightlog",
        {"events": 0, "flights": 0, "pinned_flights": 0, "errors": 0, "by_kind": {}},
    )
    lib = payload["library"]
    tools = payload["tools"]

    nonce_attr = f' nonce="{html.escape(nonce, quote=True)}"' if nonce else ""
    mode_label = "live" if serve_mode else "static snapshot"
    meta_text = f"v{payload['suite_version']} · {mode_label} · generated {payload['generated_at']}"

    window_choices = sorted({7, 14, 30, 90, days})
    range_options = "".join(
        f'<option value="{w}"{" selected" if w == days else ""}>Last {w}d</option>'
        for w in window_choices
    )
    repo_options = '<option value="__ALL__">All repositories</option>' + "".join(
        f'<option value="{html.escape(r["repo"], quote=True)}">{html.escape(r["repo"])}</option>'
        for r in win["repos"]
    )
    live_controls = (
        '<button type="button" class="btn" id="refresh-btn">Refresh</button>'
        '<label class="ctrl-group"><input type="checkbox" id="auto-refresh-toggle"> Auto-refresh (15s)</label>'
        if serve_mode
        else ""
    )

    footer_text = (
        "Local control panel &middot; Zero raw prompt text or secrets exposed &middot; Works offline"
        if control_html
        else "Read-only local snapshot &middot; Zero raw prompt text or secrets exposed &middot; Works offline"
    )
    control_script = f"<script{nonce_attr}>{control_js}</script>" if control_js else ""
    tool_cards = "".join(
        _tool_card(t, tools[t])
        for t in ("telemetry", "compact", "library", "shield", "estimate", "flightlog")
        if t in tools
    )
    tags_html = (
        "".join(
            f'<span class="tag">{html.escape(t["tag"])} ({t["count"]})</span>'
            for t in lib["top_tags"]
        )
        or '<span class="detail">No tags found.</span>'
    )
    drift_note = (
        f" · {lib['missing_synced']} missing on disk" if lib["missing_synced"] else ""
    )

    repos_table = _sortable_table(
        "repos-table",
        "Repository totals (Telemetry + Compact)",
        [
            ("Repository", "text", True),
            ("Prompts", "number", True),
            ("Tokens used", "number", True),
            ("Compact runs", "number", True),
            ("Tokens saved", "number", True),
            ("Reduction", "number", True),
        ],
        [
            [
                (r["repo"], r["repo"]),
                (_fmt_num(r["prompts"]), r["prompts"]),
                (_fmt_compact_tokens(r["tokens_used"]), r["tokens_used"]),
                (_fmt_num(r["compact_runs"]), r["compact_runs"]),
                (_fmt_compact_tokens(r["tokens_saved"]), r["tokens_saved"]),
                (_fmt_pct(r["reduction_pct"]), r["reduction_pct"] if r["reduction_pct"] is not None else -1),
            ]
            for r in win["repos"]
        ],
    )
    models_table = _sortable_table(
        "models-table",
        "Top models",
        [
            ("Model", "text", True),
            ("Prompts", "number", True),
            ("Tokens used", "number", True),
            ("Output tokens", "number", True),
        ],
        [
            [
                (m["model"], m["model"]),
                (_fmt_num(m["prompts"]), m["prompts"]),
                (_fmt_compact_tokens(m["tokens_used"]), m["tokens_used"]),
                (_fmt_compact_tokens(m["output_tokens"]), m["output_tokens"]),
            ]
            for m in tel["models"]
        ],
    )
    commands_table = _sortable_table(
        "commands-table",
        "Top compacted commands",
        [
            ("Command", "text", True),
            ("Runs", "number", True),
            ("Tokens in", "number", True),
            ("Tokens saved", "number", True),
            ("Saved %", "number", True),
        ],
        [
            [
                (c["command"], c["command"]),
                (_fmt_num(c["runs"]), c["runs"]),
                (_fmt_compact_tokens(c["tokens_in"]), c["tokens_in"]),
                (_fmt_compact_tokens(c["tokens_saved"]), c["tokens_saved"]),
                (_fmt_pct(c["pct_saved"]), c["pct_saved"]),
            ]
            for c in cmp_data["commands"]
        ],
    )

    sh_act = sh_data.get("by_action", {})
    embed_payload = {**payload, "serve_mode": serve_mode}
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<script{nonce_attr}>try{{const s=localStorage.getItem("ps-theme");if(s==="light"||s==="dark")document.querySelector('meta[name="color-scheme"]').content=s}}catch{{}}</script>
<title>PromptSuite Mission Control</title>
<style{nonce_attr}>{_CSS}</style>
</head>
<body>
<main>
<header class="topbar">
  <div>
    <h1>PromptSuite Mission Control</h1>
    <p class="meta" id="meta-line">{html.escape(meta_text)}</p>
  </div>
  <div class="controls">
    <label class="ctrl-group"><span>Window</span><select id="range-select" aria-label="Time window">{range_options}</select></label>
    <label class="ctrl-group"><span>Repo</span><select id="repo-select" aria-label="Filter by repository">{repo_options}</select></label>
    <label class="ctrl-group"><input id="search-input" type="search" aria-label="Filter tables" placeholder="Filter repos, models, commands..."></label>
    {live_controls}
    <button type="button" class="btn" id="theme-toggle" aria-label="Toggle color theme">
      <span class="theme-opt-light">&#9789; Dark</span>
      <span class="theme-opt-dark">&#9728; Light</span>
    </button>
  </div>
</header>

<section class="grid-4" aria-label="Tool status">{tool_cards}</section>
{control_html}

<section class="grid-kpis" aria-label="Suite key metrics">
  <div class="card"><div class="metric">Tokens used</div><div class="value" id="kpi-used">{_fmt_compact_tokens(k['tokens_used'])}</div><div class="detail">Telemetry total tokens</div></div>
  <div class="card"><div class="metric">Tokens saved</div><div class="value" id="kpi-saved">{_fmt_compact_tokens(k['tokens_saved'])}</div><div class="detail">PromptSuite Compact savings</div></div>
  <div class="card"><div class="metric">Effective reduction</div><div class="value" id="kpi-reduction">{_fmt_pct(k['effective_reduction_pct'])}</div><div class="detail">saved / (used + saved)</div></div>
  <div class="card"><div class="metric">Cache hit ratio</div><div class="value" id="kpi-cache">{_fmt_pct(k['cache_hit_pct'])}</div><div class="detail">cache reads / input tokens</div></div>
  <div class="card"><div class="metric">Active tools</div><div class="value" id="kpi-tools">{k['active_tools']}/{k['total_tools']}</div><div class="detail">Installed in environment</div></div>
</section>

<section class="card" aria-label="Daily token trend">
  <h2>Daily tokens used vs. tokens saved</h2>
  <div class="legend">
    <span><i class="swatch used"></i>Tokens used</span>
    <span><i class="swatch saved"></i>Tokens saved</span>
  </div>
  <div id="daily-chart-host">{_initial_chart_svg(win['daily'])}</div>
</section>

<section class="grid-2" aria-label="Per-tool summaries">
  <article class="card">
    <h2>Telemetry summary</h2>
    <div class="kv-list">
      <div class="kv"><div class="k">Prompts</div><div class="v" id="tel-prompts">{_fmt_num(tel['prompts'])}</div></div>
      <div class="kv"><div class="k">Output tokens</div><div class="v" id="tel-out">{_fmt_compact_tokens(tel['output_tokens'])}</div></div>
      <div class="kv"><div class="k">Latency p50</div><div class="v" id="tel-p50">{_fmt_ms(tel['latency_p50_ms'])}</div></div>
      <div class="kv"><div class="k">Latency p95</div><div class="v" id="tel-p95">{_fmt_ms(tel['latency_p95_ms'])}</div></div>
      <div class="kv"><div class="k">Tool fail rate</div><div class="v" id="tel-fail">{_fmt_pct(tel['tool_failure_pct'])}</div></div>
      <div class="kv"><div class="k">Failed turns</div><div class="v" id="tel-errors">{_fmt_num(tel['failed_turns'])}</div></div>
    </div>
    {_render_budgets(tel['budgets'])}
    <div class="hints">{_copy_snippet("hint-tel", localize("python -m promptsuite_telemetry dashboard && python -m promptsuite_telemetry waste"), "Copy telemetry CLI commands")}</div>
  </article>

  <article class="card">
    <h2>Compaction summary</h2>
    <div class="kv-list">
      <div class="kv"><div class="k">Runs</div><div class="v" id="cmp-runs">{_fmt_num(cmp_data['runs'])}</div></div>
      <div class="kv"><div class="k">Tokens saved</div><div class="v" id="cmp-saved">{_fmt_compact_tokens(cmp_data['tokens_saved'])}</div></div>
      <div class="kv"><div class="k">Avg reduction</div><div class="v" id="cmp-pct">{_fmt_pct(cmp_data['reduction_pct'])}</div></div>
      <div class="kv"><div class="k">Raw failures</div><div class="v" id="cmp-raw">{_fmt_num(cmp_data['raw_failures'])}</div></div>
    </div>
    {_render_compact_surfaces(cmp_data)}
    <div class="hints">{_copy_snippet("hint-cmp", localize("python -m promptsuite_compact stats --days 7 --by command && python -m promptsuite_compact raw --list"), "Copy compact CLI commands")}</div>
  </article>

  <article class="card">
    <h2>Library inventory &amp; sync</h2>
    <div class="kv-list">
      <div class="kv"><div class="k">Total templates</div><div class="v">{_fmt_num(lib['total_templates'])}</div></div>
      <div class="kv"><div class="k">Project / User</div><div class="v">{_fmt_num(lib['scopes'].get('project', 0))} / {_fmt_num(lib['scopes'].get('user', 0))}</div></div>
      <div class="kv"><div class="k">Built-in</div><div class="v">{_fmt_num(lib['scopes'].get('builtin', 0))}</div></div>
      <div class="kv"><div class="k">Claude / Copilot sync</div><div class="v">{_fmt_num(lib['claude_synced'])} / {_fmt_num(lib['copilot_synced'])}</div></div>
    </div>
    <p class="detail">Prefix: <code>{html.escape(str(lib['prefix']))}</code> · Total synced: {lib['synced_total']}{html.escape(drift_note)}</p>
    <div class="tags">{tags_html}</div>
    <div class="hints">{_copy_snippet("hint-lib", localize("python -m promptsuite_library list && python -m promptsuite_library doctor"), "Copy library CLI commands")}</div>
  </article>

  <article class="card">
    <h2>Shield guardrails</h2>
    <div class="kv-list">
      <div class="kv"><div class="k">Events</div><div class="v" id="sh-events">{_fmt_num(sh_data['events'])}</div></div>
      <div class="kv"><div class="k">Blocked</div><div class="v" id="sh-block">{_fmt_num(sh_act.get('block', 0))}</div></div>
      <div class="kv"><div class="k">Asked / Denied</div><div class="v" id="sh-tool">{_fmt_num(sh_act.get('ask', 0))} / {_fmt_num(sh_act.get('deny', 0))}</div></div>
      <div class="kv"><div class="k">Preset / Action</div><div class="v">{html.escape(str(sh_data.get('preset', 'balanced')))} / {html.escape(str(sh_data.get('tool_action', 'ask')))}</div></div>
    </div>
    {_render_shield_rules(sh_data)}
    <div class="hints">{_copy_snippet("hint-sh", localize("python -m promptsuite_shield stats --days 7 --by rule && python -m promptsuite_shield tail -n 10"), "Copy shield CLI commands")}</div>
  </article>

  <article class="card">
    <h2>Estimate accuracy</h2>
    <div class="kv-list">
      <div class="kv"><div class="k">Predictions</div><div class="v" id="est-n">{_fmt_num(est_data['estimates'])}</div></div>
      <div class="kv"><div class="k">Calibrated turns</div><div class="v" id="est-done">{_fmt_num(est_data['completed'])}</div></div>
      <div class="kv"><div class="k">Avg predicted turn</div><div class="v" id="est-turn">{_fmt_compact_tokens(est_data['avg_turn_tokens'] or 0)}</div></div>
      <div class="kv"><div class="k">Mean abs error</div><div class="v" id="est-err">{_fmt_pct(est_data['mean_abs_err_pct'])}</div></div>
      <div class="kv"><div class="k">Warned</div><div class="v" id="est-warned">{_fmt_num(est_data['warned'])}</div></div>
    </div>
    {_render_estimate_tasks(est_data)}
    <div class="hints">{_copy_snippet("hint-est", localize("python -m promptsuite_estimate accuracy --days 7 --by task && python -m promptsuite_estimate calibration show"), "Copy estimate CLI commands")}</div>
  </article>

  <article class="card">
    <h2>Flightlog</h2>
    <div class="kv-list">
      <div class="kv"><div class="k">Events</div><div class="v" id="fl-events">{_fmt_num(fl_data['events'])}</div></div>
      <div class="kv"><div class="k">Flights</div><div class="v" id="fl-flights">{_fmt_num(fl_data['flights'])}</div></div>
      <div class="kv"><div class="k">Pinned flights</div><div class="v" id="fl-pinned">{_fmt_num(fl_data['pinned_flights'])}</div></div>
      <div class="kv"><div class="k">Errors / gaps</div><div class="v" id="fl-errors">{_fmt_num(fl_data['errors'])}</div></div>
    </div>
    {_render_flightlog_kinds(fl_data)}
    <div class="hints">{_copy_snippet("hint-fl", localize("python -m promptsuite_flightlog flights --limit 10 && python -m promptsuite_flightlog verify"), "Copy flightlog CLI commands")}</div>
  </article>
</section>

<section class="card" aria-label="Repository totals">
  {repos_table}
</section>

<section class="grid-2" aria-label="Models and commands">
  <article class="card">{models_table}</article>
  <article class="card">{commands_table}</article>
</section>

<footer>{footer_text}</footer>
</main>
<script type="application/json" id="suite-data">{_safe_json_embed(embed_payload)}</script>
<script{nonce_attr}>{_JS}</script>
{control_script}
</body>
</html>
"""


def write_snapshot(
    output: str | Path,
    days: int = 7,
    *,
    cwd: str | Path | None = None,
) -> Path:
    """Collect read-only metrics and write a self-contained static HTML snapshot atomically (`0600`)."""
    payload = dashboard_data.collect_dashboard_payload(days=days, cwd=cwd)
    content = render_html(payload, serve_mode=False)
    dest = Path(output).expanduser()
    paths.atomic_write_text(dest, content, mode=0o600)
    return dest.resolve()
