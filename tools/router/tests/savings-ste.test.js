// Tests for the savings estimate (calculation_details.md) and STE wiring.
// Run: node --test tests/*.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const read = (p) => fs.readFileSync(path.join(root, p), 'utf8');

const F = { low: 0.6, medium: 1, high: 1.6, xhigh: 2.2, max: 3 };

// Round half away from zero, as the doc does.
const round = (x) => Math.sign(x) * Math.round(Math.abs(x) + 1e-9) || 0;

// Token-only estimate (calculation_details.md §2): T tier calls, prompt factor k, final effort, STE.
function savings({ calls = 1, effort = 'medium', ste = false, k = 1 }) {
  const s = ste ? 0.85 : 1;
  return {
    in: -100 * calls * (ste ? k : 1),
    out: 100 * (1 - F[effort] * s),
  };
}
const shown = (o) => `~${round(o.in)}% in / ~${round(o.out)}% out`;

test('worked examples from calculation_details.md', () => {
  const cases = [
    [{ effort: 'medium' }, '~-100% in / ~0% out'],
    [{ effort: 'low' }, '~-100% in / ~40% out'],
    [{ effort: 'medium', ste: true, k: 0.8 }, '~-80% in / ~15% out'],
    [{ effort: 'high' }, '~-100% in / ~-60% out'],
    [{ calls: 2, effort: 'medium' }, '~-200% in / ~0% out'],
    [{ calls: 0, effort: 'low' }, '~0% in / ~40% out'],
    [{ calls: 0, effort: 'low', ste: true }, '~0% in / ~49% out'],
  ];
  const doc = read('calculation_details.md');
  for (const [args, expected] of cases) {
    assert.equal(shown(savings(args)), expected);
    assert.ok(doc.includes(`\`${expected}\``), `doc lacks ${expected}`);
  }
});

test('output lookup table', () => {
  const doc = read('calculation_details.md');
  for (const effort of Object.keys(F)) {
    const off = round(savings({ effort }).out);
    const on = round(savings({ effort, ste: true }).out);
    assert.ok(doc.includes(`| ${effort} | ${off} | ${on} |`), `${effort}: ${off} / ${on}`);
  }
});

test('input lookup table', () => {
  const doc = read('calculation_details.md');
  assert.ok(doc.includes('| trivial or direct eco (`T` = 0) | 0 | 0 |'));
  assert.ok(doc.includes('| delegated (`T` = 1) | -100 | -80 |'));
  assert.ok(doc.includes('| escalated (`T` = 2) | -200 | -160 |'));
  assert.equal(savings({ calls: 1, ste: true, k: 0.8 }).in, -80);
  assert.equal(savings({ calls: 2, ste: true, k: 0.8 }).in, -160);
});

test('STE never lowers savings when k <= 1', () => {
  for (const calls of [0, 1, 2]) {
    for (const effort of Object.keys(F)) {
      const off = savings({ calls, effort });
      const on = savings({ calls, effort, ste: true, k: 0.9 });
      assert.ok(on.in >= off.in);
      assert.ok(on.out >= off.out);
    }
  }
});

test('STE off ignores k (prompt unchanged)', () => {
  assert.equal(savings({ k: 0.5 }).in, -100);
});

test('no price terms remain', () => {
  const files = ['calculation_details.md', 'agents/router.md', 'com.github.copilot/agents/router.agent.md'];
  for (const f of files) {
    const t = read(f);
    assert.doesNotMatch(t, /0\.025|price ratio|\$\d/, f);
  }
});

test('token check: 1000-token prompt, 800-token reply, one tier call', () => {
  const base = { in: 1000, out: 800 };
  const routed = { in: 1000 + 1000, out: 800 };
  assert.equal(round(100 * (1 - routed.in / base.in)), savings({}).in);
  assert.equal(round(100 * (1 - routed.out / base.out)), savings({}).out);
});

for (const f of ['agents/router.md', 'com.github.copilot/agents/router.agent.md']) {
  test(`${f} carries the documented savings constants`, () => {
    const t = read(f);
    assert.match(t, /low 0\.6, medium 1, high 1\.6/);
    assert.match(t, /0\.85 if STE is on/);
    assert.match(t, /0 for a trivial or direct eco answer, 1 when you delegated,\n\s*2 if you escalated/);
    assert.ok(t.includes('in = −100 × T × k'));
    assert.ok(t.includes('out = 100 × (1 − f × s)'));
    assert.ok(t.includes('saved ~<in>% in / ~<out>% out tokens (est.)'));
  });

  test(`${f} wires STE marker and precedence`, () => {
    const t = read(f);
    assert.ok(t.includes('Prompt Router STE for this session: on|off'));
    assert.ok(t.includes('· STE'));
    if (f === 'agents/router.md') assert.match(t, /\$\{user_config\.ste\}/);
    assert.ok(t.includes('- **STE:** on|off'));
  });
}

test('ste skill emits the marker the router parses', () => {
  const t = read('skills/ste/SKILL.md');
  assert.ok(t.includes('Prompt Router STE for this session: <on|off>'));
  assert.match(t, /Use `on` or `off`\./);
  assert.match(t, /disable-model-invocation: true/);
});

test('plugin userConfig exposes ste with auto default', () => {
  const cfg = JSON.parse(read('.claude-plugin/plugin.json')).userConfig;
  assert.equal(cfg.ste.default, 'auto');
  assert.match(cfg.ste.description, /auto.*on.*off/);
});

test('STE evals exist and grade the marker and savings line', () => {
  const dir = path.join(root, 'evals/ste');
  const cases = fs.readdirSync(dir);
  assert.ok(cases.length >= 8);
  for (const c of cases) {
    const y = fs.readFileSync(path.join(dir, c, 'case.yaml'), 'utf8');
    assert.match(y, /schema_version: "1\.1"/, c);
    assert.match(y, /graders:/, c);
  }
  const sav = fs.readFileSync(path.join(dir, 'savings-line/case.yaml'), 'utf8');
  assert.match(sav, /saved/);
});

test('every effort tiers.json accepts has a savings factor in each router doc', () => {
  const efforts = read('scripts/sync-tiers.js').match(/const EFFORTS = \[(.*?)\]/)[1].match(/'(\w+)'/g).map((e) => e.slice(1, -1));
  assert.deepEqual(Object.keys(F), efforts);
  for (const doc of ['agents/router.md', 'com.github.copilot/agents/router.agent.md']) {
    const text = read(doc).replace(/\s+/g, ' ');
    for (const e of efforts) assert.ok(text.includes(`${e} ${F[e]}`), `${doc} lacks f for ${e}`);
  }
  const calc = read('calculation_details.md').replace(/\s+/g, ' ');
  for (const e of efforts) assert.ok(calc.includes(`\`${e}\` ${F[e].toFixed(1)}`), `calculation_details.md lacks f for ${e}`);
});
