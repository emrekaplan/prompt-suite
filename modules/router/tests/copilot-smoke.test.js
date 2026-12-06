const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const { MARKER, smokeArgs, validateSmokeOutput, main } = require('../scripts/copilot-routing-smoke');

const root = path.join(__dirname, '..');
const tiers = JSON.parse(fs.readFileSync(path.join(root, 'tiers.json'), 'utf8'));
const eco = tiers.tiers.eco;
const route = `↳ balanced → eco · ${eco.copilot} · ${eco.effort} · STE · shell one-liner ` +
  '· saved ~-100% in / ~15% out tokens (est.)';

test('live smoke command requires delegation to a tool-using tier', () => {
  const args = smokeArgs();
  assert.equal(args[args.indexOf('--agent') + 1], 'prompt-router');
  assert.ok(args.includes('--allow-tool=shell(printf COPILOT_ROUTING_SMOKE_OK)'));
  assert.match(args[args.indexOf('--prompt') + 1], /Run exactly this harmless command/);
});

test('routing smoke output resolves the configured eco model and stable line', () => {
  assert.equal(validateSmokeOutput(`${MARKER}\n${route}\n`, tiers), route);
});

test('routing smoke output permits an agent-default effort fallback', () => {
  const fallback = route.replace(` · ${eco.effort} · `, ` · ${eco.effort} (agent default) · `);
  assert.equal(validateSmokeOutput(`${MARKER}\n${fallback}`, tiers), fallback);
});

test('routing smoke rejects missing delegation, extra lines and model drift', () => {
  assert.throws(() => validateSmokeOutput(route, tiers), /delegated command marker/);
  assert.throws(
    () => validateSmokeOutput(`${MARKER}\n${route}\n${route}`, tiers),
    /one routing line/,
  );
  assert.throws(
    () => validateSmokeOutput(`${MARKER}\n${route.replace(eco.copilot, 'wrong-model')}`, tiers),
    /different eco model/,
  );
  assert.throws(
    () => validateSmokeOutput(`${MARKER}\n${MARKER}\n${route}`, tiers),
    /found 2/,
  );
  assert.throws(
    () => validateSmokeOutput(`${MARKER}\n${route}\ntrailing text`, tiers),
    /final non-empty output line/,
  );
});

test('smoke runner handles successful and failed CLI execution', () => {
  assert.throws(() => main({ env: {} }), /COPILOT_GITHUB_TOKEN/);

  const calls = [];
  const read = () => JSON.stringify(tiers);
  const run = { status: 0, stdout: `\u001b[32m${MARKER}\u001b[0m\r\n${route}\r\n`, stderr: '' };
  main({ env: { GH_TOKEN: 'token' }, read, spawn: () => run, log: (line) => calls.push(line) });
  assert.deepEqual(calls, [`PASS model=${tiers.tiers.eco.copilot} delegated=eco`, route]);

  assert.throws(
    () => main({ env: { GITHUB_TOKEN: 'token' }, read, spawn: () => ({ error: new Error('spawn failed') }) }),
    /spawn failed/,
  );
  assert.throws(
    () => main({ env: { GITHUB_TOKEN: 'token' }, read, spawn: () => ({ status: 7, stderr: 'denied\n' }) }),
    /exited 7: denied/,
  );
});
