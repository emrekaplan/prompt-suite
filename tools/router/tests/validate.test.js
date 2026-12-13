// Offline validation of plugin manifests, agents, skills and strategies.
// Run: node --test tests/*.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const read = (p) => fs.readFileSync(path.join(root, p), 'utf8');
const json = (p) => JSON.parse(read(p));
const ls = (d, ext) =>
  fs.readdirSync(path.join(root, d)).filter((f) => f.endsWith(ext)).sort();

function frontmatter(text) {
  const m = text.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n/);
  if (!m) return null;
  const out = {};
  for (const line of m[1].split(/\r?\n/)) {
    const kv = line.match(/^([\w-]+):\s*(.*)$/);
    if (kv) out[kv[1]] = kv[2];
  }
  return out;
}

test('JSON files parse', () => {
  for (const f of ['plugin.json', 'settings.json', ...ls('.claude-plugin', '.json').map((n) => `.claude-plugin/${n}`)]) {
    assert.doesNotThrow(() => json(f), f);
  }
});

test('manifest versions match and are semver', () => {
  const a = json('plugin.json').version;
  const b = json('.claude-plugin/plugin.json').version;
  assert.equal(a, b);
  assert.match(a, /^\d+\.\d+\.\d+$/);
});

test('manifests share name and required fields', () => {
  const a = json('plugin.json');
  const b = json('.claude-plugin/plugin.json');
  assert.equal(a.name, b.name);
  for (const m of [a, b]) {
    for (const k of ['name', 'version', 'description']) assert.ok(m[k], k);
  }
});

test('settings default agent is the router', () => {
  assert.equal(json('settings.json').agent, 'prompt-router:router');
});

test('changelog mentions current version', () => {
  assert.ok(read('CHANGELOG.md').includes(json('plugin.json').version));
});

for (const [dir, ext] of [['agents', '.md'], ['com.github.copilot/agents', '.agent.md']]) {
  test(`${dir}: agents have matching front matter`, () => {
    for (const f of ls(dir, ext)) {
      const fm = frontmatter(read(`${dir}/${f}`));
      assert.ok(fm, `${f} missing front matter`);
      const base = f.slice(0, -ext.length);
      // The Copilot router is registered as "prompt-router".
      const expected = dir.startsWith('com.github') && base === 'router' ? 'prompt-router' : base;
      assert.equal(fm.name, expected, `${f} name`);
      assert.ok(fm.description, `${f} description`);
      assert.ok(fm.model, `${f} model`);
    }
  });
}

test('both hosts define the same agents', () => {
  const claude = ls('agents', '.md').map((f) => f.slice(0, -3));
  const copilot = ls('com.github.copilot/agents', '.agent.md').map((f) => f.slice(0, -9));
  assert.deepEqual(claude, copilot);
});

test('skills have front matter with name matching directory', () => {
  const dirs = fs.readdirSync(path.join(root, 'skills'));
  assert.ok(dirs.length > 0);
  for (const d of dirs) {
    const fm = frontmatter(read(`skills/${d}/SKILL.md`));
    assert.ok(fm, `${d} missing front matter`);
    assert.equal(fm.name, d);
    assert.ok(fm.description, `${d} description`);
  }
});

test('tier skills target existing agents', () => {
  const agents = new Set(ls('agents', '.md').map((f) => f.slice(0, -3)));
  for (const d of fs.readdirSync(path.join(root, 'skills'))) {
    const fm = frontmatter(read(`skills/${d}/SKILL.md`));
    const m = fm.agent && fm.agent.match(/^prompt-router:(.+)$/);
    if (fm.agent) {
      assert.ok(m, `${d} agent prefix`);
      assert.ok(agents.has(m[1]), `${d} -> unknown agent ${fm.agent}`);
    }
  }
});

test('strategies follow STRATEGY_FORMAT', () => {
  const sections = ['## Metadata', '## Objective', '## Decision rules', '## Escalation and fallback', '## Routing line'];
  const files = ls('strategies', '.md');
  assert.ok(files.length > 0);
  for (const f of files) {
    const text = read(`strategies/${f}`);
    assert.match(text, /^# \S/, `${f} title`);
    let last = -1;
    for (const s of sections) {
      const i = text.indexOf(`\n${s}\n`);
      assert.ok(i > last, `${f}: "${s}" missing or out of order`);
      last = i;
    }
    const id = text.match(/\*\*ID:\*\*\s*(\S+)/);
    assert.ok(id, `${f} ID`);
    assert.match(id[1], /^[a-z0-9]+(-[a-z0-9]+)*$/);
    assert.equal(id[1], f.slice(0, -3), `${f} ID matches filename`);
    assert.match(text, /\*\*Description:\*\*\s*\S/, `${f} description`);
    assert.match(text, /\*\*Version:\*\*\s*\d+/, `${f} version`);
  }
});

test('strategy rules use only valid tiers and efforts', () => {
  for (const f of ls('strategies', '.md')) {
    const text = read(`strategies/${f}`);
    for (const m of text.matchAll(/\*\*Model tier:\*\*\s*`?(\w+)`?/g)) {
      assert.ok(['eco', 'balanced', 'smart'].includes(m[1]), `${f} tier ${m[1]}`);
    }
    for (const m of text.matchAll(/\*\*Effort:\*\*\s*`?(\w+)`?/g)) {
      assert.ok(['low', 'medium', 'high'].includes(m[1]), `${f} effort ${m[1]}`);
    }
  }
});
