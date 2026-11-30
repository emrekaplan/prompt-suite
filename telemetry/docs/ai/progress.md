# Project Progress

Last updated: 2026-11-30

## Introduction

Prompt Telemetry is a local-first Python 3.11+ tool for measuring per-prompt usage from Claude Code and GitHub Copilot. It records token usage, estimated cost, latency, model, and tool-call counts in SQLite so users can inspect their AI coding-assistant usage without sending telemetry to a hosted service.

The CLI is the main entry point (`prompt_telemetry`). Claude Code hooks create prompt/session records and parse the local transcript JSONL files for model-call details. Copilot CLI and VS Code Chat export OpenTelemetry JSONL files, which the importer reads incrementally; optional Copilot CLI hooks add redacted prompt previews. Both sources feed a shared SQLite model. Stable call keys and persisted file offsets make re-imports incremental and idempotent.

The database lives under `$PROMPT_TELEMETRY_HOME`, or by default at `~/.local/share/prompt_telemetry`. Prompt previews are redacted and limited to 200 characters; capture can be disabled. Database directories and files use restrictive permissions. The CLI provides setup, hooks, import, reports, rescanning, and diagnostics. `prompt_telemetry mcp` exposes local telemetry over stdio; its query tools cap results at 200 rows, previews are opt-in, and feedback can be recorded.

The implementation is standard-library-only. Run the test suite with:

```sh
python -m unittest discover -s tests
```

## To Do

- [ ] Verify on a real Copilot export fixture that `gen_ai.usage.input_tokens` includes cached tokens before relying on the current normalization.
- [ ] Verify the shipped model price rows and effective dates before relying on cost estimates.

## Work in Progress

No active implementation work is recorded as of 2026-11-30.

For each active item, update this section at the end of each work session so another agent can continue without repeating investigation. Record the goal, latest state and decisions, changed files, validation performed and results, blockers, and the next concrete action. Use this template:

### [Work item]

- **Goal:**
- **Latest state / decisions:**
- **Files changed:**
- **Validation:**
- **Blockers / next action:**

When an item is complete, move its outcome to **Done** and remove it from this section.

## Done

- Claude Code hook ingestion, transcript parsing, and subagent-call attribution.
- Copilot OpenTelemetry file import for CLI and VS Code Chat, including optional prompt-preview hooks.
- Shared SQLite storage for sessions, prompts, model calls, prices, file offsets, tool calls, and Copilot span cross-checks.
- Incremental and idempotent imports, prompt total recomputation, pricing, and token/cost reporting.
- Privacy controls for redacted previews, capture-off mode, local-only storage, and restrictive file permissions.
- CLI commands for setup, hooks, Copilot import, stats, tail, rescan, and diagnostics.
- Stdio MCP server with daily spend, turn summary, tool statistics, and feedback tools.
- Self-contained local HTML dashboard with spend by day/repo/model, latency percentiles, and recorded tool failure rates; validated by the full `python -m unittest discover -s tests` suite.
- Automated tests covering ingestion, CLI/reporting, and MCP behavior.

## Future Work

- Investigate whether the VS Code Copilot CLI harness supports a file exporter.
- Consider a Claude `StopFailure` hook and a dedicated feedback-rating CLI command.
- Consider richer subagent views or a worker/raw-events pipeline if usage needs outgrow the current local workflow.
- Consider stronger redaction, database encryption, or automated retention controls if the privacy requirements expand.
- Revisit an OTLP receiver only if team aggregation becomes a requirement; the current local file-exporter design does not need one.
