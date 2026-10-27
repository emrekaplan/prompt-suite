# Prompt Router

A markdown-only plugin for **Claude Code** (GitHub Copilot support is planned)
that routes prompts to an **eco**, **balanced** or **smart** model tier based on
a pluggable Markdown strategy.

> **Status: M0.** The tier agents and direct tier commands work. Automatic
> routing on every prompt arrives in M1. See [`docs/PLAN.md`](docs/PLAN.md).

## Tiers

| Tier | Claude Code | Default effort |
|---|---|---|
| eco | Haiku 5.5 | medium |
| balanced | Sonnet 5.5 | medium |
| smart | Opus 5.5 | medium |

## Install

From a local checkout:

```bash
claude --plugin-dir /path/to/prompt_router
```

## Usage

Run a task directly on one tier:

```text
/prompt-router:eco <task>
/prompt-router:balanced <task>
/prompt-router:smart <task>
```

## Strategies

Strategies are plain Markdown files in [`strategies/`](strategies/), written in
the [shared strategy format](docs/STRATEGY_FORMAT.md). This repo ships
`balanced` (the default), `eco` and `smart`. The router that applies them
arrives in M1.

## Development

```bash
claude plugin validate --strict .
```

CI runs the same check on every push and pull request.

## License

MIT
