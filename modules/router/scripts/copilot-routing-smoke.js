#!/usr/bin/env node
'use strict';

const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const MARKER = 'COPILOT_ROUTING_SMOKE_OK';

function escapeRegex(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function smokeArgs() {
  const prompt = [
    'Run exactly this harmless command: printf COPILOT_ROUTING_SMOKE_OK.',
    'Return only the command output, followed by the required Prompt Router routing line.',
  ].join(' ');
  return [
    '--plugin-dir', ROOT,
    '--agent', 'prompt-router',
    '--prompt', prompt,
    '--trust-folder',
    '--no-ask-user',
    '--no-auto-update',
    '--allow-tool=shell(printf COPILOT_ROUTING_SMOKE_OK)',
    '-s',
  ];
}

function validateSmokeOutput(raw, tiers) {
  const output = raw.replace(/\x1b\[[0-9;]*m/g, '');
  const lines = output.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const markerLines = lines.filter((line) => line === MARKER);
  if (markerLines.length !== 1) {
    throw new Error(`expected one delegated command marker, found ${markerLines.length}`);
  }

  const routingLines = lines.filter((line) => line.startsWith('↳'));
  if (routingLines.length !== 1) {
    throw new Error(`expected one routing line, found ${routingLines.length}`);
  }
  const model = tiers.tiers.eco.copilot;
  const effort = tiers.tiers.eco.effort;
  const pattern = new RegExp(
    `^↳ balanced → eco · ${escapeRegex(model)} · ${escapeRegex(effort)}` +
    String.raw`(?: \(agent default\))? · STE · .+ · saved ~-?\d+% in / ~-?\d+% out tokens \(est\.\)$`,
  );
  if (!pattern.test(routingLines[0])) {
    throw new Error(`routing line drifted or resolved a different eco model: ${routingLines[0]}`);
  }
  if (routingLines[0] !== lines.at(-1)) {
    throw new Error('routing line must be the final non-empty output line');
  }
  return routingLines[0];
}

function main({
  env = process.env,
  read = fs.readFileSync,
  spawn = spawnSync,
  log = console.log,
} = {}) {
  if (!env.COPILOT_GITHUB_TOKEN && !env.GH_TOKEN && !env.GITHUB_TOKEN) {
    throw new Error(
      'set COPILOT_GITHUB_TOKEN to a user-owned fine-grained PAT with Copilot Requests permission',
    );
  }
  const tiers = JSON.parse(read(path.join(ROOT, 'tiers.json'), 'utf8'));
  const run = spawn('copilot', smokeArgs(), {
    cwd: path.join(ROOT, '../..'),
    env,
    encoding: 'utf8',
    maxBuffer: 2 * 1024 * 1024,
  });
  if (run.error) throw run.error;
  if (run.status !== 0) {
    throw new Error(`Copilot CLI exited ${run.status}: ${(run.stderr || '').trim()}`);
  }
  const line = validateSmokeOutput(run.stdout, tiers);
  log(`PASS model=${tiers.tiers.eco.copilot} delegated=eco`);
  log(line);
}

if (require.main === module) {
  try {
    main();
  } catch (error) {
    console.error(`FAIL ${error.message}`);
    process.exitCode = 1;
  }
}

module.exports = { MARKER, smokeArgs, validateSmokeOutput, main };
