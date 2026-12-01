# Project Progress

Last updated: 2026-12-01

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
- [ ] Verify the Claude hook config in `cli.CLAUDE_HOOKS` (`args` array, `"async": true`) against the current Claude Code hooks docs.

### Review backlog (from the 2026-12-01 code review; batches 1 and 2 are done)

Batch 3 (low fixes):

- [ ] `stats --days` accepts 0/negative; reuse `_positive_int`.
- [ ] `os.umask(0o077)` runs at import time in `db.py` and affects the host process.
- [ ] Redaction gaps: only the first token of `password: "a b"` is masked; missing `AIza…`, `xox[bp]-…`, npm and Stripe tokens. The prompt SHA-256 is unsalted.
- [ ] `SessionEnd` does not close open prompts.
- [ ] Convert the dynamic `setattr` test registration to plain `unittest` methods.

Feature ideas:

- Quick wins: `feedback` CLI command; `init --apply` (safe merge into `settings.json`); `export` (CSV/JSON); `prune`/retention by age; `show <prompt_id>` per-call breakdown incl. subagents; `stats --by session|tool` and `--since/--until`; `prices update` plus a user override CSV in the data home; `doctor` that validates hook JSON instead of substring matching.
- Medium: budget thresholds with alerts; dashboard time-series, cache-hit ratio and cost per tool; Claude `StopFailure` hook; Windows support (`chmod`, `PATH`).

## Work in Progress

No active implementation work is recorded as of 2026-12-01.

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
- Review batch 2 (2026-12-01): `prompts.cost_usd` is now the sum over priced calls (NULL only when none is priced) and the new `cost_incomplete` flag marks prompts with unpriced calls (schema v3; existing prompts are recomputed on upgrade; `stats`, dashboard and MCP report the flag); `prices._cache` keeps a strong reference and checks connection identity, so a recycled `id()` can't serve stale rows; MCP `daily_spend`/`turn_summary` now use local-time days and the `stats` window, exclude pending `cph:%` rows, and import new Copilot telemetry (throttled, 1 s budget) before answering; Copilot retention truncation only touches files quiet for 60 s and re-checks size/mtime/inode immediately before truncating (a microsecond window remains, since the exporter is not coordinated); added `.github/workflows/ci.yml` (tests on 3.11/3.12/3.13, ruff, mypy), `[tool.ruff]`/`[tool.mypy]` config and a `dev` extras group. Found by ruff: `dashboard.py` used a backslash inside an f-string expression, a `SyntaxError` on Python 3.11 that made the dashboard module unimportable there (fixed; the empty-table `colspan` and "None unpriced" display were fixed with it). 45 tests pass on 3.11, 3.12 and 3.13; `ruff check` and `mypy` are clean. Files: `db.py`, `prices.py`, `mcp_server.py`, `copilot.py`, `report.py`, `dashboard.py`, `pyproject.toml`, `.github/workflows/ci.yml`, `tests/test_batch2.py`.
- Review batch 1 (2026-12-01): `db.to_ns` parsed ISO strings via float timestamps and could lose 1 ms, which made `test_claude_flow` flaky (about 1 in 3 runs) and could misattribute tokens to the previous prompt; it now uses integer math. Also added a `rowid` tiebreaker in `claude.prompt_for_ts`/`_current_prompt`; git branch names keep slashes (`feature/x`); `PRAGMA user_version` schema versioning plus a `meta` table that stores the `prices.csv` hash, so existing DBs migrate and reload/reprice shipped prices on connect; MCP server hardened (non-object requests, notifications get no reply, `ping`, tool execution errors returned as `isError` results, unexpected exceptions no longer kill the server). 36 tests pass; 60 consecutive suite runs had 0 failures. Files: `db.py`, `claude.py`, `prices.py`, `mcp_server.py`, `tests/`.

## Future Work

- Investigate whether the VS Code Copilot CLI harness supports a file exporter.
- Consider a Claude `StopFailure` hook and a dedicated feedback-rating CLI command.
- Consider richer subagent views or a worker/raw-events pipeline if usage needs outgrow the current local workflow.
- Consider stronger redaction, database encryption, or automated retention controls if the privacy requirements expand.
- Revisit an OTLP receiver only if team aggregation becomes a requirement; the current local file-exporter design does not need one.
