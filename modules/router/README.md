# Prompt Router
[![CI](https://github.com/emrekaplan/prompt-suite/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/emrekaplan/prompt-suite/actions/workflows/ci.yml?query=branch%3Amain)

A markdown-only plugin for **Claude Code** and **GitHub Copilot** (CLI and
VS Code) that routes every prompt to an **eco**, **balanced** or **smart** model tier
based on a pluggable Markdown strategy.

> **Status: v1.4.** Claude Code is tested end to end. GitHub Copilot files are
> built from the official docs and load in Copilot CLI, but routing on Copilot
> has not been run live yet. See [`docs/PLAN.md`](docs/PLAN.md) §11.

## How it works

While the plugin is enabled, a small **router** agent (Haiku, low effort)
runs the main session. For each prompt it either:

- answers a trivial question itself (no tools, no files needed);
- answers a straightforward, read-only eco explanation of at most one file
  itself; or
- selects a tier and hands the work to that tier's agent.

The router reuses a strategy read while it remains in the conversation. The
eco fast path runs at the router's **low** effort even when the strategy asks
for medium, and shows the actual effort in the routing line. Edits, commands,
reviews, high-effort rules and harder tasks still go to a tier agent. The fast
path applies only when the router is the main agent, not when its skill runs
inside another agent.

Every reply ends with one routing line:

```text
↳ balanced → smart · Opus · medium · multi-file refactor
```

The line reads: strategy → tier · model · effort · reason. It also ends with
an estimate of the tokens saved (see below).

[Prompt Telemetry](https://github.com/emrekaplan/prompt-suite/tree/main/modules/telemetry) parses this line to measure the real tokens of
each tier (`prompt_telemetry routing`). Keep its format stable: a change to
the `↳ strategy → tier · model · effort ·` prefix needs a matching change to
`ROUTE_RE` in `telemetry/prompt_telemetry/claude.py`.

## Token savings estimate

The routing line ends with an estimate of the tokens routing saved:

```text
↳ balanced → eco · Haiku · low · rename · saved ~-100% in / ~40% out tokens (est.)
```

- It counts tokens, not money: compared with sending the same prompt straight
  to a model at medium effort, without the router and without STE.
- **Input** is usually negative. The router reads your prompt, as any main
  agent would, and the tier reads it again. STE shortens the copy sent to the
  tier, so it reduces the loss. Trivial and direct eco answers have no second
  read (`~0% in`).
- **Output** comes from the effort the strategy picked (`low` writes fewer
  tokens, `high` more) and from STE's shorter replies.
- The cheaper model a tier uses lowers your bill but not the token count, so it
  is not part of this figure. For measured tokens per tier, use [Prompt
  Telemetry](https://github.com/emrekaplan/prompt-suite/tree/main/modules/telemetry)
  (`prompt_telemetry routing`), or `/cost` for actual usage.
- It is an estimate, not a measurement: the plugin can't read real token counts.
- Shown after the reason, and after ` · STE` when STE is on. Not shown when
  routing is off. The same formula applies on GitHub Copilot.
- Formulas and assumptions: [`calculation_details.md`](calculation_details.md).

## Tiers

| Tier | Claude Code | GitHub Copilot | Default effort |
|---|---|---|---|
| router | `haiku` (Haiku) | GPT-6 Luna | low |
| eco | `haiku` (Haiku) | GPT-6 Luna | medium |
| balanced | `sonnet` (Sonnet) | GPT-6.1 Terra | medium |
| smart | `opus` (Opus) | GPT-6.1 Sol | medium |

Strategy rules pick the effort for each prompt, so a tier can also run at `low`
or `high`.

Models and default efforts come from [`tiers.json`](tiers.json):

- Claude Code tiers use model aliases (`haiku`, `sonnet`, `opus`), so they move
  to the newest model of each family without a plugin update. The routing line
  names the family only.
- To use other models, set `ANTHROPIC_DEFAULT_HAIKU_MODEL`,
  `ANTHROPIC_DEFAULT_SONNET_MODEL` or `ANTHROPIC_DEFAULT_OPUS_MODEL` to a model
  ID. These variables set what each alias resolves to, so they change it for
  your whole Claude Code session, not only for the router. On some providers
  (for example Bedrock) an alias resolves to an older version: pin one with
  these variables.
- `CLAUDE_CODE_EFFORT_LEVEL` sets one effort for every agent and overrides the
  tiers' effort.
- To change the plugin itself, edit `tiers.json` and run
  `node scripts/sync-tiers.js`. It rewrites the agent files, the routing tables,
  this table and the eval graders; the tests fail while any of them differ.

## Install

In Claude Code 2.1.275 or later:

```text
/plugin marketplace add emrekaplan/prompt-suite
/plugin install prompt-router@prompt-suite
```

From a local checkout:

```bash
claude --plugin-dir /path/to/prompt-suite/modules/router
```

For a release download, use the `prompt-suite-<version>.zip` (or `.tar.gz`) asset of the
[Prompt Suite release](https://github.com/emrekaplan/prompt-suite/releases/latest).
Extract it, then point `--plugin-dir` at its `prompt-router-claude-<version>`
directory.

With `--plugin-dir`, the `strategy` setting can't be configured, so the router
uses `balanced`. Install from a marketplace to choose a strategy.

## Permissions

The router reads strategy files from the plugin's folder, which is outside your
project, so Claude Code asks for permission the first time. To allow it once and
for all, add this to `~/.claude/settings.json`:

```json
{ "permissions": { "allow": ["Read(~/.claude/plugins/**)"] } }
```

If the router can't read a strategy file (missing, or permission denied), it
uses its built-in copy of the `balanced` rules and says so once:
`Strategy <id> not found; using balanced.`

## Choosing a strategy

Set the plugin's `strategy` option to `balanced` (default), `eco`, `smart` or
any strategy you added, using `/plugin configure` in Claude Code.

To switch for the current session only:

```text
/prompt-router:strategy            # list strategies, mark the active one
/prompt-router:strategy eco        # use eco for the rest of this session
```

An unknown ID is rejected and the current strategy stays active.

After changing a strategy file or adding a project override during a session,
reselect the active ID with `/prompt-router:strategy <id>` to refresh it on the
next routed request. Strategy reuse is based on visible conversation history,
not a persistent cache; it may require another read after compaction. Failed
reads are retried.

| Strategy | Routing |
|---|---|
| balanced | Hard tasks → smart, normal coding → balanced, simple asks → eco |
| eco | Almost everything → eco; clearly hard tasks → balanced |
| smart | Simple asks → balanced, everything else → smart |

## Run a task on one tier

Skip routing for a single task:

```text
/prompt-router:eco <task>
/prompt-router:balanced <task>
/prompt-router:smart <task>
```

## Turning it off

- For the rest of this session: `/prompt-router:off`. Everything then goes to
  the balanced tier, and the routing line reads
  `↳ off → balanced · Sonnet · medium · routing off`.
  `/prompt-router:strategy <id>` turns routing back on.
- For the rest of this session, stop the routing skill: `/prompt-router:prompt-router off`.
  The skill then does nothing. `/prompt-router:prompt-router on` (or no
  argument) turns it back on. This applies to the skill, not to the router
  agent when it is the main agent.
- For a whole session: `claude --agent <another agent>`.
- Entirely: disable the plugin.

## Upgrade and uninstall

See [Upgrade and uninstall](../../README.md#upgrade-and-uninstall) in the suite README. In short:

- Claude Code: `/plugin marketplace update prompt-suite`, then `/plugin update prompt-router@prompt-suite`. Remove with `/plugin uninstall prompt-router@prompt-suite`.
- Copilot CLI: `copilot plugin update prompt-router` and `copilot plugin uninstall prompt-router`.
- With `--plugin-dir`: point it at the new folder to upgrade; stop passing it and delete the folder to uninstall.

## STE-style writing

Simplified Technical English (STE, ASD-STE100) is a controlled way of writing
for technical text. It uses short active sentences, one instruction per
sentence, common words and a consistent vocabulary. The result is easier to
read, harder to misread and usually shorter, which saves tokens. This plugin
uses an STE-inspired style, not certified STE.

On by default. When on, the router rewrites your request in short, plain
sentences before it sends it to a tier, and asks the tier to reply the same
way: active voice, one instruction per sentence, lists for steps. For a direct
eco answer, the router applies the same reply style without rewriting the
request.

- For the rest of this session: `/prompt-router:ste on` or `/prompt-router:ste off` (use `off` to turn it off).
- For every session: set the plugin option `ste` to `on` (`auto` is the
  default and uses the strategy's setting).
- For one strategy: add a `## Writing style` section with `- **STE:** on`
  (see `docs/STRATEGY_FORMAT.md`).

Order of precedence: session command, then plugin option, then strategy, then off.
The routing line shows ` · STE` before the reason when it is on.

- Routing uses your original prompt, so STE never changes the tier or effort.
- Code, identifiers, paths, commands, error text, quotes, URLs and numbers are copied exactly.
- It applies to chat text only, not to files the agent writes.
- The direct commands `/prompt-router:eco|balanced|smart` skip the router, so they skip STE.

## Strategies

Strategies are plain Markdown files in [`strategies/`](strategies/), written in
the [shared strategy format](docs/STRATEGY_FORMAT.md).

## Adding a strategy

1. Copy an existing strategy file, e.g. `strategies/balanced.md`.
2. Pick a unique, lowercase kebab-case ID and use it as the filename and the
   **ID** in `## Metadata` (e.g. `docs-heavy` → `docs-heavy.md`).
3. Write its objective and decision rules. Rules are checked in order and the
   first match wins, so put specific rules before general ones.
4. Save it in one of two places:
   - `.prompt-router/strategies/` in your project (only that project), or
   - `strategies/` in the plugin (everywhere).

   A project file overrides a plugin file with the same ID.
5. Select it with `/prompt-router:strategy <id>` or the `strategy` option.

No code or plugin changes are needed.

## GitHub Copilot

The same folder is also a Copilot plugin: the root `plugin.json` (Agent Plugins
1.0), agents in `com.github.copilot/agents/`, and the shared `skills/` and
`strategies/`.

**Install (Copilot CLI):**

```bash
copilot plugin install emrekaplan/prompt-suite:modules/router
# or, from a local checkout:
copilot --plugin-dir /path/to/prompt-suite/modules/router
```

For a release download, use the `prompt-suite-<version>.zip` (or `.tar.gz`) asset of the
[Prompt Suite release](https://github.com/emrekaplan/prompt-suite/releases/latest).
Extract it, then point `--plugin-dir` at its `prompt-router-copilot-<version>`
directory.

In VS Code, install it as an agent plugin from the same repository.

**Turn routing on.** Copilot has no setting that makes a plugin agent the
default, so select the router yourself:

- CLI: `copilot --agent prompt-router`, or `/agent` in a session.
- VS Code: pick **prompt-router** in the agents dropdown.

**Differences from Claude Code:**

- Commands have no prefix: `/strategy [id]`, `/off`, `/ste on|off`, `/eco`,
  `/balanced`, `/smart`.
- There are no plugin settings (`strategy`, `ste`). The default is `balanced`; use
  `/strategy <id>` to switch for the session. STE is on unless you run
  `/ste off` or a strategy turns it off.
- If the delegation tool can't take a per-call effort, the tier runs at its
  default and the line shows `medium (agent default)`.
- If a model name in an agent file isn't available on your plan, Copilot
  silently uses the session model instead. Check `/usage` after a first run.

## Development

```bash
claude plugin validate --strict ../..                       # marketplace (suite root)
claude plugin validate --strict .claude-plugin/plugin.json  # plugin
```

CI runs the same check on pull requests that touch the router and on every push to `main`.

Routing evals (100 labeled prompts, run with `claude plugin eval`) live in
`evals/`; see `evals/README.md` for the command, metrics and gates. Release
steps are in `docs/RELEASE.md`, changes in `CHANGELOG.md`. The router ships in
the Prompt Suite release (automatic on merge to `main`, see the [suite README](../../README.md)): a zip
and tar.gz per host with the runtime files only (no tests, evals or docs).

### Live Copilot routing smoke test

The live smoke path is intentionally separate from ordinary PR CI. It uses the
owner's Copilot authentication, asks the router to delegate a harmless command,
and verifies that the final reply contains the command marker, the configured
eco model and exactly one stable routing line:

```bash
npm install -g @github/copilot
export COPILOT_GITHUB_TOKEN="<user-owned fine-grained PAT with Copilot Requests permission>"
node modules/router/scripts/copilot-routing-smoke.js
```

Run it from the repository root. The offline parser checks remain credential-free:

```bash
node --test modules/router/tests/copilot-smoke.test.js
```

The live command fails when Copilot CLI exits unsuccessfully, resolves a model
different from `tiers.json`, skips delegation, emits no or multiple routing
lines, or drifts from the documented routing-line shape. It does not accept the
default GitHub Actions token as Copilot evidence; an owner must supply a PAT.

## License

MIT
