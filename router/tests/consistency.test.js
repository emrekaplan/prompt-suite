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

const routers = [
  ['agents/router.md', 'agents', '.md', 'model'],
  ['com.github.copilot/agents/router.agent.md', 'com.github.copilot/agents', '.agent.md', 'model'],
];

for (const [router, dir, ext] of routers) {
  test(`${router}: routing-line table matches tier models`, () => {
    const text = read(router);
    for (const tier of ['eco', 'balanced', 'smart']) {
      const model = read(`${dir}/tier-${tier}${ext}`).match(/^model: (.+)$/m)[1];
      const row = text.match(new RegExp(`^\\| ${tier} \\| (.+) \\|$`, 'm'));
      assert.ok(row, `${tier} row`);
      if (dir === 'agents') {
        // Claude ids look like claude-haiku-5-5; table shows "Haiku 5.5".
        const m = model.match(/^claude-(\w+)-(\d+)-(\d+)$/);
        assert.ok(m, model);
        assert.equal(row[1].toLowerCase(), `${m[1]} ${m[2]}.${m[3]}`);
      }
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
