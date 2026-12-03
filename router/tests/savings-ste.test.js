// Tests for the savings estimate (calculation_details.md) and STE wiring.
// Run: node --test tests/*.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const read = (p) => fs.readFileSync(path.join(root, p), 'utf8');

const R = { router: 0.025, eco: 0.025, balanced: 0.5, smart: 1 };
const F = { low: 0.6, medium: 1, high: 1.6 };
const OVERHEAD = 0.025;

// Round half away from zero, as the doc does (-2.5 -> -3, 47.5 -> 48).
const round = (x) => Math.sign(x) * Math.round(Math.abs(x) + 1e-9);

function savings({ tiers, effort, ste = false, k = 1, trivial = false }) {
  const s = ste ? 0.85 : 1;
  if (trivial) {
    return {
      in: 100 * (1 - OVERHEAD),
      out: 100 * (1 - R.router * F.low * s),
    };
  }
  const sumR = tiers.reduce((a, t) => a + R[t], 0);
  const final = tiers[tiers.length - 1];
  return {
    in: 100 * (1 - (ste ? k : 1) * sumR - OVERHEAD),
    out: 100 * (1 - R[final] * F[effort] * s),
  };
}
const shown = (o) => `~${round(o.in)}% in / ~${round(o.out)}% out`;

test('worked examples from calculation_details.md', () => {
  const cases = [
    [{ tiers: ['eco'], effort: 'medium' }, '~95% in / ~98% out'],
    [{ tiers: ['eco'], effort: 'medium', ste: true, k: 0.8 }, '~96% in / ~98% out'],
    [{ tiers: ['balanced'], effort: 'medium' }, '~48% in / ~50% out'],
    [{ tiers: ['balanced'], effort: 'medium', ste: true, k: 0.8 }, '~58% in / ~58% out'],
    [{ tiers: ['smart'], effort: 'high' }, '~-3% in / ~-60% out'],
    [{ tiers: ['eco', 'balanced'], effort: 'medium' }, '~45% in / ~50% out'],
    [{ trivial: true }, '~98% in / ~99% out'],
  ];
  const doc = read('calculation_details.md');
  for (const [args, expected] of cases) {
    assert.equal(shown(savings(args)), expected);
    assert.ok(doc.includes(`\`${expected}\``), `doc lacks ${expected}`);
  }
});

test('output lookup table (STE off)', () => {
  const table = {
    eco: [98.5, 97.5, 96.0],
    balanced: [70, 50, 20],
    smart: [40, 0, -60],
  };
  for (const [tier, vals] of Object.entries(table)) {
    ['low', 'medium', 'high'].forEach((e, i) => {
      const out = savings({ tiers: [tier], effort: e }).out;
      assert.ok(Math.abs(out - vals[i]) < 1e-9, `${tier}/${e}: ${out}`);
    });
  }
});

test('input lookup table (STE off)', () => {
  const want = { eco: 95, balanced: 47.5, smart: -2.5 };
  for (const [tier, v] of Object.entries(want)) {
    assert.ok(Math.abs(savings({ tiers: [tier], effort: 'medium' }).in - v) < 1e-9);
  }
  assert.equal(savings({ trivial: true }).in, 97.5);
});

test('STE never lowers savings when k <= 1', () => {
  for (const tier of ['eco', 'balanced', 'smart']) {
    for (const effort of Object.keys(F)) {
      const off = savings({ tiers: [tier], effort });
      const on = savings({ tiers: [tier], effort, ste: true, k: 0.9 });
      assert.ok(on.in >= off.in);
      assert.ok(on.out >= off.out);
    }
  }
});

test('STE off ignores k (prompt unchanged)', () => {
  const a = savings({ tiers: ['balanced'], effort: 'medium', k: 0.5 });
  assert.equal(a.in, 47.5);
});

test('escalation: input sums tiers, output uses final tier', () => {
  const r = savings({ tiers: ['eco', 'balanced'], effort: 'medium' });
  assert.ok(Math.abs(r.in - 45) < 1e-9);
  assert.ok(Math.abs(r.out - 50) < 1e-9);
});

test('direct eco and its escalation do not double-count the router', () => {
  assert.equal(shown(savings({ trivial: true })), '~98% in / ~99% out');
  assert.equal(shown(savings({ tiers: ['balanced'], effort: 'medium' })), '~48% in / ~50% out');
  for (const f of ['agents/router.md', 'com.github.copilot/agents/router.agent.md']) {
    assert.match(read(f), /Eco fast path: use the trivial-answer formulas/);
    assert.match(read(f), /only the delegated tier's `r`/);
  }
});

test('negative savings are kept', () => {
  assert.equal(round(savings({ tiers: ['smart'], effort: 'high' }).out), -60);
});

test('dollar check: 1000-token prompt, 800-token reply, balanced/medium', () => {
  const base = (1000 * 4 + 800 * 20) / 1e6;
  const routed = (1000 * 2 + 1000 * 0.1 + 800 * 10) / 1e6;
  assert.ok(Math.abs(base - 0.02) < 1e-12);
  assert.ok(Math.abs(routed - 0.0101) < 1e-12);
  const inSaved = 1 - (1000 * 2 + 1000 * 0.1) / (1000 * 4);
  assert.ok(Math.abs(inSaved - 0.475) < 1e-12);
});

for (const f of ['agents/router.md', 'com.github.copilot/agents/router.agent.md']) {
  test(`${f} carries the documented savings constants`, () => {
    const t = read(f);
    assert.match(t, /eco or router 0\.025, balanced 0\.5, smart 1/);
    assert.match(t, /low 0\.6, medium 1, high 1\.6/);
    assert.match(t, /0\.85 if STE is on/);
    assert.ok(t.includes('in = 100 × (1 − k × r − 0.025)'));
    assert.ok(t.includes('out = 100 × (1 − r × f × s)'));
    assert.ok(t.includes('saved ~<in>% in / ~<out>% out (est.)'));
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
