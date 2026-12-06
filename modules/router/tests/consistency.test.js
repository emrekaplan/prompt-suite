// Eval case structure and release-checklist consistency checks.
// Run: node --test tests/*.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const read = (p) => fs.readFileSync(path.join(root, p), 'utf8');

function cases(dir) {
  const out = [];
  const walk = (d) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else if (e.name === 'case.yaml') out.push(p);
    }
  };
  walk(path.join(root, dir));
  return out;
}

test('every eval case has schema, name, tags, prompt and graders', () => {
  const files = cases('evals');
  assert.ok(files.length > 50);
  const names = new Set();
  for (const f of files) {
    const t = fs.readFileSync(f, 'utf8');
    const rel = path.relative(root, f);
    assert.match(t, /^schema_version: "1\.1"$/m, rel);
    const name = t.match(/^name: (\S+)$/m);
    assert.ok(name, `${rel} name`);
    assert.ok(!names.has(name[1]), `duplicate name ${name[1]}`);
    names.add(name[1]);
    assert.match(t, /^tags: \[.+\]$/m, rel);
    assert.match(t, /^\s+prompt: \|$/m, rel);
    assert.match(t, /^graders:$/m, rel);
    assert.match(t, /name: format/, `${rel} format grader`);
  }
});

test('routing cases are named <label>-<case> and tagged with their label', () => {
  for (const f of cases('evals/routing')) {
    const [label, dir] = path.relative(path.join(root, 'evals/routing'), f).split(path.sep);
    const t = fs.readFileSync(f, 'utf8');
    assert.ok(['router', 'eco', 'balanced', 'smart'].includes(label), label);
    assert.match(t, new RegExp(`^name: ${label}-${dir}$`, 'm'), f);
    assert.match(t, new RegExp(`^tags: \\[[^\\]]*\\b${label}\\b`, 'm'), f);
  }
});

test('eval grader regexes compile', () => {
  for (const f of cases('evals')) {
    const t = fs.readFileSync(f, 'utf8');
    for (const m of t.matchAll(/pattern: '((?:[^']|'')*)'/g)) {
      assert.doesNotThrow(() => new RegExp(m[1].replace(/''/g, "'")), `${f}: ${m[1]}`);
    }
  }
});

const sync = require('../scripts/sync-tiers.js');

const routers = [
  ['agents/router.md', 'agents', '.md', 'claude'],
  ['com.github.copilot/agents/router.agent.md', 'com.github.copilot/agents', '.agent.md', 'copilot'],
];

test('every generated file matches tiers.json (run node scripts/sync-tiers.js)', () => {
  const drift = Object.entries(sync.plan()).filter(([, [cur, want]]) => cur !== want).map(([f]) => f);
  assert.deepEqual(drift, []);
});

test('tiers.json is validated', () => {
  const fs2 = require('node:fs');
  const os = require('node:os');
  const tmp = fs2.mkdtempSync(path.join(os.tmpdir(), 'tiers-'));
  const good = JSON.parse(read('tiers.json'));
  const bad = [
    [(c) => delete c.tiers.smart, /missing tier smart/],
    [(c) => (c.tiers.eco.effort = 'turbo'), /eco.effort/],
    [(c) => (c.tiers.eco.claude = 'gpt-6'), /eco.claude/],
    [(c) => (c.tiers.eco.copilot = 'A | B'), /eco.copilot/],
  ];
  for (const [mutate, msg] of bad) {
    const c = structuredClone(good);
    mutate(c);
    const f = path.join(tmp, 'tiers.json');
    fs2.writeFileSync(f, JSON.stringify(c));
    assert.throws(() => sync.load(f), msg);
  }
  const pinned = structuredClone(good);
  pinned.tiers.smart.claude = 'claude-opus-5-5';
  fs2.writeFileSync(path.join(tmp, 'p.json'), JSON.stringify(pinned));
  assert.equal(sync.load(path.join(tmp, 'p.json')).smart.claude, 'claude-opus-5-5');
});

test('sync command reports drift, checks clean plans, and writes only changed files', () => {
  const logs = [];
  const errors = [];
  const writes = [];
  const clean = { 'a': ['same', 'same'] };
  assert.equal(sync.main(['--check'], {
    planner: () => clean,
    log: (value) => logs.push(value),
    error: (value) => errors.push(value),
  }), 0);
  assert.deepEqual(logs, ['All files match tiers.json.']);

  const drifted = { 'a': ['old', 'new'], 'b': ['same', 'same'] };
  assert.equal(sync.main(['--check'], {
    planner: () => drifted,
    log: (value) => logs.push(value),
    error: (value) => errors.push(value),
  }), 1);
  assert.match(errors[0], /a/);

  assert.equal(sync.main([], {
    planner: () => drifted,
    write: (file, value) => writes.push([file, value]),
    log: (value) => logs.push(value),
  }), 0);
  assert.equal(writes.length, 1);
  assert.equal(writes[0][1], 'new');
  assert.match(logs.at(-1), /Updated 1 files/);

  sync.main([], { planner: () => clean, log: (value) => logs.push(value) });
  assert.equal(logs.at(-1), 'Nothing to update.');
});

test('Claude display names: alias shows the family, a full ID shows the version', () => {
  assert.equal(sync.claudeDisplay('haiku'), 'Haiku');
  assert.equal(sync.claudeDisplay('fable'), 'Fable');
  assert.equal(sync.claudeDisplay('claude-opus-5-5'), 'Opus 5.5');
  assert.equal(sync.claudeDisplay('claude-sonnet-5'), 'Sonnet 5');
});

test('no hard-coded model versions in the router instructions', () => {
  for (const [router] of routers) {
    const body = read(router).split(/\n---\n/).slice(1).join('\n---\n');
    const prose = body.replace(/^\| .*\|$/gm, '');  // the generated table may name models
    assert.doesNotMatch(prose, /(Haiku|Sonnet|Opus|Fable) \d|GPT-\d/, router);
  }
});

for (const [router, dir, ext, host] of routers) {
  test(`${router}: routing-line table matches tier agents`, () => {
    const text = read(router);
    const cfg = sync.load();
    for (const tier of sync.TIERS) {
      const file = tier === 'router' ? router : `${dir}/tier-${tier}${ext}`;
      const fm = read(file);
      assert.equal(fm.match(/^model: (.+)$/m)[1], cfg[tier][host], file);
      const row = text.match(new RegExp(`^\\| ${tier} \\| (.+) \\| (\\w+) \\|$`, 'm'));
      assert.ok(row, `${tier} row`);
      const want = host === 'claude' ? sync.claudeDisplay(cfg[tier].claude) : cfg[tier].copilot;
      assert.deepEqual([row[1], row[2]], [want, cfg[tier].effort]);
    }
  });

  test(`${router}: built-in balanced rules match strategies/balanced.md`, () => {
    const builtin = read(router).match(/Built-in `balanced` rules:\n([\s\S]*?)\n\n/)[1];
    const tiers = [...builtin.matchAll(/→ (eco|balanced|smart), (low|medium|high)/g)].map((m) => `${m[1]}/${m[2]}`);
    const strat = read('strategies/balanced.md').split('## Decision rules')[1].split('\n## ')[0];
    const want = [...strat.matchAll(/\*\*Model tier:\*\*\s*`?(\w+)`?[\s\S]*?\*\*Effort:\*\*\s*`?(\w+)`?/g)].map((m) => `${m[1]}/${m[2]}`);
    assert.deepEqual(tiers, want.slice(0, tiers.length));
  });

  test(`${router}: strategy reuse is invalidated on reselection and failed reads`, () => {
    const text = read(router);
    assert.match(text, /reuse that successful read while it is visible/);
    assert.match(text, /even for the same ID, invalidates earlier reads/);
    assert.match(text, /reload if you know either\nstrategy location changed/);
    assert.match(text, /Do not cache\nfailed reads/);
  });

  test(`${router}: direct eco explanations preserve the read-only boundary`, () => {
    const text = read(router);
    assert.match(text, /main router agent, the selected tier is eco at low or medium/);
    assert.match(text, /explanation of at most one\nfile/);
    assert.match(text, /Do not use this fast path for\nedits, commands, reviews, multi-file investigation/);
    assert.match(text, /routing line: this is the router's actual effort/);
    assert.match(text, /strategy's escalation rule\nand delegate once/);
  });
}

test('routing skill reuses its host-specific procedure, but not the main-agent fast path', () => {
  const text = read('skills/prompt-router/SKILL.md');
  assert.match(text, /successful read of the applicable file is still visible/);
  assert.match(text, /Otherwise read the file/);
  assert.match(text, /If you know the file\nhas changed, read it again/);
  assert.match(text, /do not use its eco fast\npath/);
});
