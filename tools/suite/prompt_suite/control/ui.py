"""Mission Control page: the dashboard sections plus live activity, lifecycle and config panels."""

from __future__ import annotations

import html
import json
from typing import Any

from . import jobs, page

_CSS = """
.mc-banner { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin: 12px 0; }
.mc-banner input { font: inherit; padding: 6px 8px; border: 1px solid var(--line); border-radius: 6px; background: var(--card); color: var(--ink); inline-size: 11ch; }
.mc-pill { padding: 2px 10px; border-radius: 999px; border: 1px solid var(--line); font-size: 13px; }
.mc-pill.on { color: var(--good); border-color: var(--good); }
.mc-pill.off { color: var(--warn); border-color: var(--warn); }
.mc-form { display: grid; gap: 10px; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); align-items: end; }
.mc-form label { display: grid; gap: 4px; font-size: 13px; color: var(--muted); }
.mc-form select, .mc-form input[type=text], .mc-form input[type=number] { font: inherit; padding: 6px 8px; border: 1px solid var(--line); border-radius: 6px; background: var(--card); color: var(--ink); }
.mc-row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 10px; }
.mc-log { margin: 10px 0 0; padding: 10px; max-block-size: 320px; overflow: auto; background: var(--card-2); border: 1px solid var(--line); border-radius: 8px; font: 12px/1.4 ui-monospace, monospace; white-space: pre-wrap; word-break: break-word; }
.mc-cfg { display: grid; gap: 8px; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); }
.mc-cfg div { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.mc-cfg span.k { min-inline-size: 11em; font-size: 13px; color: var(--muted); }
.mc-feed td, .mc-feed th { padding: 4px 8px; text-align: start; font-size: 13px; }
.mc-feed { inline-size: 100%; border-collapse: collapse; }
.mc-err { color: var(--miss); }
.mc-manual code { display: block; margin: 4px 0; }
dialog { border: 1px solid var(--line); border-radius: 12px; background: var(--card); color: var(--ink); max-inline-size: 460px; }
dialog::backdrop { background: rgb(0 0 0 / 0.5); }
.mc-hidden { display: none !important; }
"""

_JS = r"""
(() => {
  const $ = (id) => document.getElementById(id);
  const boot = JSON.parse($('mc-boot').textContent);
  let csrf = boot.csrf;
  let unlocked = boot.unlocked;
  const writable = boot.mode !== 'read-only';

  function setText(el, text) { el.textContent = text; }
  function cell(row, text) { const td = document.createElement('td'); td.textContent = text; row.appendChild(td); }

  function refreshLock() {
    const pill = $('mc-pill');
    pill.className = 'mc-pill ' + (unlocked ? 'on' : 'off');
    setText(pill, boot.mode === 'read-only' ? 'read-only' : unlocked ? 'actions enabled' : 'locked (read-only)');
    $('mc-unlock-box').classList.toggle('mc-hidden', !(writable && !unlocked));
    $('mc-hint').classList.toggle('mc-hidden', unlocked);
    document.querySelectorAll('[data-write]').forEach((el) => { el.disabled = !unlocked; });
  }

  async function post(path, body) {
    const res = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf || '' },
      body: JSON.stringify(body || {}),
    });
    let data = {};
    try { data = await res.json(); } catch {}
    return { ok: res.ok, status: res.status, data };
  }

  $('mc-unlock-btn')?.addEventListener('click', async () => {
    const r = await post('/api/unlock', { code: $('mc-code').value });
    if (r.ok) { csrf = r.data.csrf; unlocked = true; setText($('mc-msg'), ''); refreshLock(); }
    else setText($('mc-msg'), r.data.error || 'unlock failed');
  });

  // ---- jobs -------------------------------------------------------------
  function renderJob(snap) {
    const job = snap.job;
    const head = $('mc-job-head');
    if (!job) { setText(head, 'No job has run in this session.'); }
    else { setText(head, `${job.action}: ${job.state}${job.returncode === null ? '' : ' (exit ' + job.returncode + ')'}  ·  ${job.command}`); }
    const log = $('mc-log');
    setText(log, (snap.log || []).join('\n'));
    log.scrollTop = log.scrollHeight;
    $('mc-cancel').disabled = !(unlocked && job && job.state === 'running');
  }

  async function runAction(action, params) {
    const r = await post('/api/jobs', { action, params });
    setText($('mc-msg'), r.ok ? '' : (r.data.error || 'request failed'));
  }

  function gatherLifecycle(extra) {
    const action = $('mc-action').value;
    const params = { source: $('mc-source').value, installer: $('mc-installer').value, ...extra };
    if (params.source === 'path') params.from = $('mc-from').value;
    if (params.source === 'github') { params.version = $('mc-version').value; }
    const tools = [...document.querySelectorAll('.mc-tool:checked')].map((c) => c.value);
    if (tools.length && tools.length < document.querySelectorAll('.mc-tool').length) params.tools = tools;
    if (action === 'init') { params.apply = !!extra.apply; params.target = $('mc-target').value; }
    if (action === 'on' || action === 'off') params.guard = $('mc-guard').checked;
    return { action, params };
  }

  function syncForm() {
    const a = $('mc-action').value;
    const src = $('mc-source').value;
    const install = a === 'install' || a === 'upgrade';
    $('mc-source-box').classList.toggle('mc-hidden', !install);
    $('mc-from-box').classList.toggle('mc-hidden', !(install && src === 'path'));
    $('mc-version-box').classList.toggle('mc-hidden', !(install && src === 'github'));
    $('mc-target-box').classList.toggle('mc-hidden', a !== 'init');
    $('mc-guard-box').classList.toggle('mc-hidden', !(a === 'on' || a === 'off'));
    $('mc-purge-box').classList.toggle('mc-hidden', a !== 'uninstall');
    $('mc-preview').classList.toggle('mc-hidden', !(install || a === 'init'));
  }
  $('mc-action').addEventListener('change', syncForm);
  $('mc-source').addEventListener('change', syncForm);
  syncForm();

  $('mc-preview').addEventListener('click', () => {
    const { action, params } = gatherLifecycle({ dry_run: true, apply: false });
    runAction(action, params);
  });
  $('mc-run').addEventListener('click', () => {
    const a = $('mc-action').value;
    if (a === 'uninstall') { $('mc-confirm').showModal(); return; }
    const { action, params } = gatherLifecycle({ dry_run: false, apply: true });
    runAction(action, params);
  });
  $('mc-confirm-go').addEventListener('click', () => {
    const purge = $('mc-purge').checked;
    const typed = $('mc-typed').value;
    const { action, params } = gatherLifecycle({});
    params.confirm = purge ? typed : true;
    params.purge = purge;
    $('mc-confirm').close();
    runAction(action, params);
  });
  $('mc-confirm-cancel').addEventListener('click', () => $('mc-confirm').close());
  $('mc-cancel').addEventListener('click', () => post('/api/jobs/cancel', {}));

  // ---- config forms -----------------------------------------------------
  const cfgHost = $('mc-cfg');
  for (const [key, spec] of Object.entries(boot.fields)) {
    const row = document.createElement('div');
    const label = document.createElement('span');
    label.className = 'k';
    label.textContent = key;
    row.appendChild(label);
    let input = null;
    if (!spec.button) {
      if (spec.options) {
        input = document.createElement('select');
        for (const o of spec.options) { const opt = document.createElement('option'); opt.value = o; opt.textContent = o; input.appendChild(opt); }
      } else {
        input = document.createElement('input');
        input.type = 'text';
        input.setAttribute('aria-label', key);
      }
      row.appendChild(input);
    }
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn';
    btn.dataset.write = '1';
    btn.textContent = spec.button ? key.endsWith('apply') ? 'Sync now' : 'Preview sync' : 'Apply';
    btn.addEventListener('click', () => runAction('config', { key, value: input ? input.value : '' }));
    row.appendChild(btn);
    cfgHost.appendChild(row);
  }

  // ---- activity ---------------------------------------------------------
  function renderActivity(act) {
    const fl = $('mc-inflight');
    fl.replaceChildren();
    if (!act.in_flight.length) { const tr = document.createElement('tr'); cell(tr, 'No turns in flight.'); fl.appendChild(tr); }
    for (const e of act.in_flight) {
      const tr = document.createElement('tr');
      cell(tr, e.tool); cell(tr, e.id); cell(tr, e.client); cell(tr, e.model); cell(tr, e.since); cell(tr, String(e.tokens));
      fl.appendChild(tr);
    }
    const feed = $('mc-feed');
    feed.replaceChildren();
    for (const e of act.feed) {
      const tr = document.createElement('tr');
      cell(tr, e.ts); cell(tr, e.tool); cell(tr, e.kind); cell(tr, e.detail); cell(tr, String(e.tokens));
      feed.appendChild(tr);
    }
  }

  async function poll() {
    try {
      const [a, s] = await Promise.all([fetch('/api/activity', { cache: 'no-store' }), fetch('/api/state', { cache: 'no-store' })]);
      if (a.ok) renderActivity(await a.json());
      if (s.ok) renderJob((await s.json()).job);
    } catch {}
  }

  if (window.EventSource) {
    const es = new EventSource('/api/events');
    es.addEventListener('job', (ev) => renderJob(JSON.parse(ev.data)));
    es.addEventListener('activity', (ev) => renderActivity(JSON.parse(ev.data)));
    es.onerror = () => { es.close(); setInterval(poll, 5000); };
  } else {
    setInterval(poll, 5000);
  }
  poll();
  refreshLock();
})();
"""


def _tool_checks() -> str:
    names = ("router", "telemetry", "compact", "library", "shield", "estimate")
    return "".join(
        f'<label><input type="checkbox" class="mc-tool" value="{n}" checked> {n}</label>' for n in names
    )


def _panel_html(mode: str) -> str:
    hint = (
        "This server was started with --read-only: actions are disabled."
        if mode == "read-only"
        else "Actions are disabled until you enter the one-time code printed in the terminal."
    )
    return f"""
<section class="card" aria-label="Mission Control">
  <h2>Mission Control</h2>
  <div class="mc-banner">
    <span class="mc-pill off" id="mc-pill">locked</span>
    <span id="mc-unlock-box" class="mc-hidden">
      <label>Unlock code <input id="mc-code" type="text" inputmode="numeric" autocomplete="off" maxlength="8"></label>
      <button type="button" class="btn" id="mc-unlock-btn">Unlock</button>
    </span>
    <span class="detail" id="mc-hint">{html.escape(hint)}</span>
    <span class="mc-err" id="mc-msg" role="alert"></span>
  </div>

  <h3>Lifecycle</h3>
  <div class="mc-form">
    <label>Action
      <select id="mc-action">
        <option value="install">install</option><option value="upgrade">upgrade</option>
        <option value="init">init (hooks)</option><option value="on">on</option><option value="off">off</option>
        <option value="uninstall">uninstall</option>
      </select>
    </label>
    <label id="mc-source-box">Source
      <select id="mc-source"><option value="auto">auto (local checkout / bundle)</option><option value="github">GitHub release</option><option value="path">path or URL</option></select>
    </label>
    <label id="mc-from-box" class="mc-hidden">Path or HTTPS URL <input id="mc-from" type="text" autocomplete="off"></label>
    <label id="mc-version-box" class="mc-hidden">Version (blank = latest) <input id="mc-version" type="text" autocomplete="off" placeholder="1.2.3"></label>
    <label id="mc-target-box" class="mc-hidden">Library sync target
      <select id="mc-target"><option value="user">user</option><option value="project">project</option></select>
    </label>
    <label>Installer
      <select id="mc-installer"><option value="auto">auto</option><option value="uv">uv</option><option value="pip">pip</option></select>
    </label>
    <label id="mc-guard-box" class="mc-hidden"><span>Compact guard</span><input id="mc-guard" type="checkbox"></label>
    <label id="mc-purge-box" class="mc-hidden"><span>Also purge local data</span><input id="mc-purge" type="checkbox"></label>
  </div>
  <div class="mc-row">{_tool_checks()}</div>
  <div class="mc-row">
    <button type="button" class="btn" id="mc-preview" data-write="1">Preview (dry run)</button>
    <button type="button" class="btn" id="mc-run" data-write="1">Run</button>
    <button type="button" class="btn" id="mc-cancel" disabled>Cancel job</button>
  </div>
  <p class="detail mc-manual">Manual steps (cannot run from the browser):
    <code>/plugin marketplace add lunaai-lab/prompt-suite</code> then <code>/plugin install prompt-router@prompt-suite</code> (Claude Code router plugin)
    <code>python -m pip uninstall prompt-suite</code> (remove the suite itself)
  </p>

  <h3>Job log</h3>
  <div class="detail" id="mc-job-head">No job has run in this session.</div>
  <pre class="mc-log" id="mc-log" aria-live="polite" tabindex="0"></pre>

  <h3>Configure</h3>
  <div class="mc-cfg" id="mc-cfg"></div>
</section>

<section class="grid-2" aria-label="Live activity">
  <article class="card">
    <h2>In-flight turns</h2>
    <table class="mc-feed"><thead><tr><th>Tool</th><th>Id</th><th>Client</th><th>Model</th><th>Since</th><th>Tokens</th></tr></thead><tbody id="mc-inflight"></tbody></table>
  </article>
  <article class="card">
    <h2>Recent activity</h2>
    <table class="mc-feed"><thead><tr><th>Time</th><th>Tool</th><th>Kind</th><th>Detail</th><th>Tokens</th></tr></thead><tbody id="mc-feed"></tbody></table>
  </article>
</section>

<dialog id="mc-confirm" aria-labelledby="mc-confirm-title">
  <h3 id="mc-confirm-title">Confirm uninstall</h3>
  <p>This removes hooks, synced files and packages for the selected tools.</p>
  <p class="detail">If you ticked "Also purge local data", type <b>DELETE</b> to confirm.</p>
  <label>Type DELETE <input id="mc-typed" type="text" autocomplete="off"></label>
  <div class="mc-row">
    <button type="button" class="btn" id="mc-confirm-go">Uninstall</button>
    <button type="button" class="btn" id="mc-confirm-cancel">Cancel</button>
  </div>
</dialog>
"""


def render_page(
    payload: dict[str, Any],
    *,
    nonce: str,
    mode: str,
    unlocked: bool,
    csrf: str | None,
) -> str:
    """Render the interactive Mission Control page (nonce-bound CSP, no inline handlers)."""
    boot = {"mode": mode, "unlocked": unlocked, "csrf": csrf, "fields": jobs.describe_fields()}
    safe_boot = json.dumps(boot).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    attr = f' nonce="{html.escape(nonce, quote=True)}"'
    control_html = (
        f"<style{attr}>{_CSS}</style>"
        + _panel_html(mode)
        + f'<script type="application/json" id="mc-boot">{safe_boot}</script>'
    )
    return page.render_html(
        payload, serve_mode=True, nonce=nonce, control_html=control_html, control_js=_JS
    )


__all__ = ["render_page"]
