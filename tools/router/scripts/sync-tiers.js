#!/usr/bin/env node
// Writes tier models and default efforts from tiers.json into every file that names them,
// and regenerates the shared name, description and body of the eco/balanced/smart tier agents.
//   node scripts/sync-tiers.js          rewrite the files
//   node scripts/sync-tiers.js --check  list files that differ and exit 1 (used by the tests)
'use strict';
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const TIERS = ['router', 'eco', 'balanced', 'smart'];
const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'];
const ALIASES = ['haiku', 'sonnet', 'opus', 'fable'];

function load(file = path.join(root, 'tiers.json')) {
  const cfg = JSON.parse(fs.readFileSync(file, 'utf8')).tiers;
  for (const t of TIERS) {
    const v = cfg && cfg[t];
    if (!v) throw new Error(`tiers.json: missing tier ${t}`);
    if (!EFFORTS.includes(v.effort)) throw new Error(`tiers.json: ${t}.effort must be one of ${EFFORTS.join(', ')}`);
    if (!ALIASES.includes(v.claude) && !/^claude-[a-z]+(-\d+)+$/.test(v.claude)) {
      throw new Error(`tiers.json: ${t}.claude must be an alias (${ALIASES.join(', ')}) or a full claude-* model ID`);
    }
    if (typeof v.copilot !== 'string' || !v.copilot.trim() || /[|·\n]/.test(v.copilot)) {
      throw new Error(`tiers.json: ${t}.copilot must be a model name without | or ·`);
    }
  }
  return cfg;
}

// "haiku" -> "Haiku"; "claude-opus-5-5" -> "Opus 5.5". An alias names the family only, because the
// version it resolves to depends on the provider and changes when a new model ships.
function claudeDisplay(model) {
  const m = model.match(/^claude-([a-z]+)-(\d+(?:-\d+)*)$/);
  const [family, version] = m ? [m[1], m[2].replace(/-/g, '.')] : [model, null];
  const name = family[0].toUpperCase() + family.slice(1);
  return version ? `${name} ${version}` : name;
}

const display = (cfg, host, tier) => (host === 'claude' ? claudeDisplay(cfg[tier].claude) : cfg[tier].copilot);

function setKey(text, key, value, file) {
  const re = new RegExp(`^${key}: .*$`, 'm');
  if (!re.test(text)) throw new Error(`${file}: no ${key} line`);
  return text.replace(re, `${key}: ${value}`);
}

// What every tier agent (eco, balanced, smart) shares across hosts. router.md is hand-written.
const TIER_DESCRIPTIONS = {
  eco: 'Handles simple, well-scoped tasks cheaply.',
  balanced: 'Handles normal, well-scoped coding work.',
  smart: 'Handles hard tasks that need deep or broad reasoning.',
};
const TIER_BODY = `
You are a Prompt Router tier agent. Complete the task you were given fully,
using whatever tools it needs. Return only the result for the user.

If the task is clearly beyond what you can do reliably (needs deeper reasoning,
broad multi-file design, or you are stuck), reply with exactly one line and
nothing else:
ESCALATE: <one-sentence reason>
`;

function frontmatter(text, host, tier, cfg, file) {
  const [, fm, body] = text.match(/^(---\n[\s\S]*?\n---\n)([\s\S]*)$/) || [];
  if (!fm) throw new Error(`${file}: no frontmatter`);
  let out = setKey(fm, 'model', cfg[tier][host], file);
  for (const key of host === 'claude' ? ['effort'] : ['reasoningEffort', 'reasoning-effort']) {
    out = setKey(out, key, cfg[tier].effort, file);
  }
  if (tier === 'router') return out + body;
  out = setKey(out, 'name', `tier-${tier}`, file);
  out = setKey(out, 'description', `Prompt Router ${tier} tier. ${TIER_DESCRIPTIONS[tier]}`, file);
  return out + TIER_BODY;
}

// The routing table in a router agent: | Tier | Model | Default effort |
function routerTable(text, host, cfg, file) {
  const re = /^\| Tier \| Model \| Default effort \|\n\|---\|---\|---\|\n(?:\|.*\|\n)+/m;
  if (!re.test(text)) throw new Error(`${file}: no "| Tier | Model | Default effort |" table`);
  const rows = TIERS.map((t) => `| ${t} | ${display(cfg, host, t)} | ${cfg[t].effort} |`).join('\n');
  return text.replace(re, `| Tier | Model | Default effort |\n|---|---|---|\n${rows}\n`);
}

// The README tiers table: | Tier | Claude Code | GitHub Copilot | Default effort |
function readmeTable(text, cfg, file) {
  const head = '| Tier | Claude Code | GitHub Copilot | Default effort |';
  const re = new RegExp(`^${head.replace(/[|]/g, '\\|')}\\n\\|---\\|---\\|---\\|---\\|\\n(?:\\|.*\\|\\n)+`, 'm');
  if (!re.test(text)) throw new Error(`${file}: no tiers table`);
  const rows = TIERS.map((t) => `| ${t} | \`${cfg[t].claude}\` (${display(cfg, 'claude', t)}) | ${cfg[t].copilot} | ${cfg[t].effort} |`);
  return text.replace(re, `${head}\n|---|---|---|---|\n${rows.join('\n')}\n`);
}

// Eval graders that check the routing line: '→ <tier> · <model> · <effort> · '
const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
function evalPatterns(text, cfg) {
  return text.replace(/(pattern: '→ )(router|eco|balanced|smart)( · )[^·']+?( · )/g,
    (_, a, tier, b, c) => `${a}${tier}${b}${escapeRe(display(cfg, 'claude', tier))}${c}`);
}

function evalFiles(dir = path.join(root, 'evals')) {
  const out = [];
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) out.push(...evalFiles(p));
    else if (e.name === 'case.yaml') out.push(p);
  }
  return out;
}

// Every generated file, as [path relative to router/, function from current text to wanted text].
function targets(cfg) {
  const list = [];
  for (const t of TIERS) {
    const claude = t === 'router' ? 'agents/router.md' : `agents/tier-${t}.md`;
    const copilot = t === 'router' ? 'com.github.copilot/agents/router.agent.md' : `com.github.copilot/agents/tier-${t}.agent.md`;
    list.push([claude, (s) => frontmatter(s, 'claude', t, cfg, claude)]);
    list.push([copilot, (s) => frontmatter(s, 'copilot', t, cfg, copilot)]);
  }
  list.push(['agents/router.md', (s) => routerTable(s, 'claude', cfg, 'agents/router.md')]);
  list.push(['com.github.copilot/agents/router.agent.md',
    (s) => routerTable(s, 'copilot', cfg, 'com.github.copilot/agents/router.agent.md')]);
  list.push(['README.md', (s) => readmeTable(s, cfg, 'README.md')]);
  for (const f of evalFiles()) list.push([path.relative(root, f), (s) => evalPatterns(s, cfg)]);
  return list;
}

// Apply all rewrites in memory: {file: [current, wanted]}.
function plan(cfg = load()) {
  const files = {};
  for (const [rel, fn] of targets(cfg)) {
    if (!files[rel]) {
      const cur = fs.readFileSync(path.join(root, rel), 'utf8');
      files[rel] = [cur, cur];
    }
    files[rel][1] = fn(files[rel][1]);
  }
  return files;
}

function main(argv, {
  planner = plan,
  write = fs.writeFileSync,
  log = console.log,
  error = console.error,
} = {}) {
  const files = planner();
  const drift = Object.entries(files).filter(([, [cur, want]]) => cur !== want).map(([rel]) => rel);
  if (argv.includes('--check')) {
    if (drift.length) {
      error(`Out of sync with tiers.json (run node scripts/sync-tiers.js):\n  ${drift.join('\n  ')}`);
      return 1;
    }
    log('All files match tiers.json.');
    return 0;
  }
  for (const rel of drift) write(path.join(root, rel), files[rel][1]);
  log(drift.length ? `Updated ${drift.length} files:\n  ${drift.join('\n  ')}` : 'Nothing to update.');
  return 0;
}

module.exports = { load, claudeDisplay, plan, main, TIERS };
if (require.main === module) process.exitCode = main(process.argv.slice(2));
