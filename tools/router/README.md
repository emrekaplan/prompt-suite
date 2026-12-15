# Prompt Router

Markdown-only plugin for **Claude Code** and **GitHub Copilot** (CLI and VS Code) that routes every prompt to an `eco`, `balanced`, or `smart` model tier using a pluggable Markdown strategy, with optional STE-style concise phrasing.

## `/promptsuite router ...`

With the PromptSuite skill installed (`python -m prompt_suite init --apply`), `/promptsuite router ste on`, `/promptsuite router strategy eco` and `/promptsuite router eco|balanced|smart|off` forward to this plugin's skills of the same name, so one command prefix covers every tool. Router has no command line, so nothing is executed outside the chat.

## Tiers

| Tier | Claude Code | GitHub Copilot | Default effort |
|---|---|---|---|
| router | `haiku` (Haiku) | GPT-6 Luna | low |
| eco | `haiku` (Haiku) | GPT-6 Luna | medium |
| balanced | `sonnet` (Sonnet) | GPT-6.1 Terra | medium |
| smart | `opus` (Opus) | GPT-6.1 Sol | medium |

Models and default efforts come from [`tiers.json`](tiers.json).

## Usage

### Basics

Prompt normally. Each reply includes a routing line (`↳ strategy → tier · model · effort · reason · saved ...`). Skip routing for a single task with a direct tier command:

```text
/prompt-router:strategy                  # list strategies and mark the active one
/prompt-router:strategy eco              # switch strategy for this session (balanced | eco | smart | custom)
/prompt-router:eco <task>                # run one task directly on eco (also :balanced, :smart)
```

On **GitHub Copilot**, select the router agent (`copilot --agent prompt-router`, `/agent`, or **prompt-router** in the VS Code agents dropdown) and omit the prefix: `/strategy`, `/eco`, `/balanced`, `/smart`, `/off`, `/ste`.

### On / Off

- **Claude Code:** enabled automatically once installed. Turn routing off for the session with `/prompt-router:off` (routes to `balanced`; resume with `/prompt-router:strategy <id>`), bypass for a session with `claude --agent <other>`, or disable the plugin.
- **Copilot:** switch away from the `prompt-router` agent or run `/off` in-session.
- **STE-style writing (on by default):** toggle per session with `/prompt-router:ste on|off` (Copilot: `/ste on|off`).

### Configuration

- **Plugin options (Claude Code):** `/plugin configure` sets default `strategy` (`balanced`, `eco`, `smart`, or custom ID) and `ste` (`auto`, `on`, `off`). With `--plugin-dir`, default strategy is fixed to `balanced` (switch per session with `/prompt-router:strategy <id>`).
- **Avoid strategy permission prompts (Claude Code):** add `"Read(~/.claude/plugins/**)"` to `permissions.allow` in `~/.claude/settings.json`.
- **Custom strategies:** add `<id>.md` to `.prompt-router/strategies/` (project override) or `strategies/` (global) using [`docs/STRATEGY_FORMAT.md`](docs/STRATEGY_FORMAT.md).
- **Model/effort overrides (Claude Code):** set `ANTHROPIC_DEFAULT_HAIKU_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_OPUS_MODEL`, or `CLAUDE_CODE_EFFORT_LEVEL`.

## Install, update, and uninstall

### Install

| Host | Command |
|---|---|
| Claude Code (marketplace) | `/plugin marketplace add lunaai-lab/prompt-suite` then `/plugin install prompt-router@prompt-suite` |
| Copilot CLI | `copilot plugin install lunaai-lab/prompt-suite:tools/router` |
| VS Code Copilot | Install as an agent plugin from `lunaai-lab/prompt-suite` |
| Local / release zip | `claude --plugin-dir <dir>` or `copilot --plugin-dir <dir>` (`tools/router` or extracted `prompt-router-<host>-<version>`) |

### Update

- **Claude Code:** `/plugin marketplace update prompt-suite`, then `/plugin update prompt-router@prompt-suite` and restart (if no update is found, uninstall and reinstall).
- **Copilot CLI:** `copilot plugin update prompt-router` (or `--all`).
- **Local / release zip:** point `--plugin-dir` at the new extracted folder and remove the old one.

### Uninstall

- **Claude Code:** `/plugin uninstall prompt-router@prompt-suite` (optionally `/plugin marketplace remove prompt-suite`). Remove `"Read(~/.claude/plugins/**)"` from `~/.claude/settings.json` if added.
- **Copilot CLI:** `copilot plugin uninstall prompt-router`.
- **Local / release zip:** stop passing `--plugin-dir` and delete the extracted folder.

## Docs

[Strategy format](docs/STRATEGY_FORMAT.md) · [Savings math](calculation_details.md) · [Routing evals](evals/README.md) · [`CHANGELOG.md`](CHANGELOG.md)
