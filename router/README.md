# Prompt Router

A markdown-only plugin for **Claude Code** (GitHub Copilot support is planned)
that routes every prompt to an **eco**, **balanced** or **smart** model tier
based on a pluggable Markdown strategy.

> **Status: M1.** Every prompt is routed. Session commands and project
> strategies arrive in M2. See [`docs/PLAN.md`](docs/PLAN.md).

## How it works

While the plugin is enabled, a small **router** agent (Haiku 5.5, low effort)
runs the main session. For each prompt it either:

- answers a trivial question itself (no tools, no files needed), or
- reads the active strategy, picks a tier and effort, and hands the work to that
  tier's agent.

Every reply ends with one routing line:

```text
↳ balanced → smart · Opus 5.5 · medium · multi-file refactor
```

The line reads: strategy → tier · model · effort · reason.

## Tiers

| Tier | Claude Code | Default effort |
|---|---|---|
| router | Haiku 5.5 | low |
| eco | Haiku 5.5 | medium |
| balanced | Sonnet 5.5 | medium |
| smart | Opus 5.5 | medium |

Strategy rules pick the effort for each prompt, so a tier can also run at `low`
or `high`.

## Install

From a local checkout:

```bash
claude --plugin-dir /path/to/prompt_router
```

With `--plugin-dir`, the `strategy` setting can't be configured, so the router
uses `balanced`. Install from a marketplace to choose a strategy.

## Permissions

The router reads strategy files from the plugin's folder, which is outside your
project, so Claude Code asks for permission the first time. To allow it once and
for all, add this to `~/.claude/settings.json`:

```json
{ "permissions": { "allow": ["Read(~/.claude/plugins/**)"] } }
```

If the router can't read a strategy file, it uses its built-in copy of the
`balanced` rules and says so once.

## Choosing a strategy

Set the plugin's `strategy` option to `balanced` (default), `eco` or `smart`,
using `/plugin configure` in Claude Code.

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

- For one session: `claude --agent <another agent>`.
- Entirely: disable the plugin.

## Strategies

Strategies are plain Markdown files in [`strategies/`](strategies/), written in
the [shared strategy format](docs/STRATEGY_FORMAT.md). Adding your own strategy
files arrives in M2.

## Development

```bash
claude plugin validate --strict .
```

CI runs the same check on every push and pull request.

## License

MIT
