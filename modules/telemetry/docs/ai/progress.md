# Project Progress

Last updated: 2026-12-06

## Introduction

Prompt Telemetry is a local-first Python 3.11+ tool for measuring per-prompt usage from Claude Code and GitHub Copilot. It records token usage (and Copilot AI units), latency, model, and tool-call counts in SQLite so users can inspect their AI coding-assistant usage without sending telemetry to a hosted service.

The CLI is the main entry point (`prompt_telemetry`). Claude Code hooks create prompt/session records and parse the local transcript JSONL files for model-call details. Copilot CLI and VS Code Chat export OpenTelemetry JSONL files, which the importer reads incrementally; optional Copilot CLI hooks add redacted prompt previews. Both sources feed a shared SQLite model. Stable call keys and persisted file offsets make re-imports incremental and idempotent.

The database lives under `$PROMPT_TELEMETRY_HOME`, or by default at `~/.local/share/prompt_telemetry`. Prompt previews are redacted and limited to 200 characters; capture can be disabled. Database directories and files use restrictive permissions. The CLI provides setup, hooks, import, reports, rescanning, and diagnostics. `prompt_telemetry mcp` exposes local telemetry over stdio; its query tools cap results at 200 rows, previews are opt-in, and feedback can be recorded.

The implementation is standard-library-only. Run the test suite with:

```sh
python -m unittest discover -s tests
```

## To Do

- [ ] Verify on a real Copilot export fixture that `gen_ai.usage.input_tokens` includes cached tokens before relying on the current normalization.
- [ ] Tune the waste/anomaly thresholds (`insights.py` constants) on a real multi-week database. Sessions with 1-hour cache writes now use a 1-hour lifetime (1.1.0).
- [x] Releases are automatic: a merge to `main` that passes `validate` runs `Release Prompt Suite`, which tags `v<X.Y.Z>` (from Conventional Commits or `VERSION`) and publishes the GitHub Release. No manual tag push is needed. After a merge, check the run and its assets.
- [ ] Check `ROUTE_RE` against real Prompt Router replies in a live Claude Code transcript (tests use hand-written lines that follow `router/agents/router.md`).
- [x] Verify the Claude hook config in `cli.CLAUDE_HOOKS` (`args` array, `"async": true`) against the current Claude Code hooks docs (checked 2026-12-03: both are documented).
- [x] Verify `cli.COPILOT_HOOKS` against GitHub's Copilot CLI hooks reference (checked 2026-12-03): `version: 1`, `~/.copilot/hooks/*.json`, `exec` + `args` (Copilot CLI only), `timeoutSec`, and the `userPromptSubmitted` / `agentStop` / `sessionEnd` events are all documented. The camelCase payloads carry no event name, so `copilot._infer_event` relies on `prompt` / `reason`; that matches the documented payloads.

### Review backlog (from the 2026-12-01 code review; batches 1-3 are done)

Feature ideas:

- Quick wins: done in 1.4.0 (see Done). `stats --by tool` became the `tools` command; `prices update` (download) was dropped because the tool makes no network requests, and 2.0.0 removed prices altogether.
- Medium: budget caps done in 1.6.0 (they warn; a blocking `UserPromptSubmit` hook is possible but would need a synchronous hook). Dashboard time-series, cache-hit ratio, cost per tool and the `StopFailure` hook are done in 1.7.0. Windows and macOS support: done in 2.2.0 (CI on all three).

New feature ideas (brainstormed 2026-12-01; none verified against the available data yet; check that each needed signal exists in Claude transcripts / Copilot OTel exports before starting):

- Token efficiency insights (2.0.0 dropped all money figures; ideas are token-only):
  - Tokens per outcome: link prompts to git commits/PRs made during the session and show tokens per merged change.
- Quality and feedback:
  - Retry detector: a near-duplicate prompt soon after a failed or low-rated turn, matched with the keyed hash (no stored text).
  - Auto-ratings inferred from tool failures, interrupts and retries; label them "inferred" and keep manual ratings as ground truth.
  - Rating vs tokens view.
  - Prompt A/B tagging (`--tag`) to compare tokens, latency and rating across experiments.
- Workflow integration:
  - Per-repo budgets: done in 1.6.0 (`.prompt_telemetry.toml`, `budget`).
  - AI-usage summary for PR descriptions or git trailers: done in 1.9.0 (`pr-summary`).
  - Weekly digest report: mostly covered by `summary --auto md` (1.5.0, rolling 7 days in the data directory).
- Observability depth:
  - Tool leaderboard by failure rate, latency and downstream tokens.
  - Cache health score for 5-minute vs 1-hour cache windows.
  - Claude Code vs Copilot comparison per repo and period (note the unit difference: tokens vs AI units).
- Platform and data:
  - Versioned SQL views: done in 1.6.0 (`v_prompts`, `v_llm_calls`, `v_tool_calls`, `v_daily`, plus `sql`).
  - Parquet/DuckDB export for heavy analysis without touching the live DB.
  - Reader plugin interface for other assistants' local logs.
  - Redaction test corpus/fuzzing: done in 1.9.0 (`tests/redaction/`, found 5 leaking token kinds and a slow regex).
- Waste detector and anomaly alerts are done (see Done). Their dashboard sections and the status line alert count are done (1.7.0). Suggested next: tune the thresholds on real data.
- Trade-offs: outcome linking and auto-ratings are valuable but noisy; anything that stores more per prompt works against the privacy-first design, so prefer derived signals and hashes over text.

## Work in Progress

No active implementation work is recorded as of 2026-12-06.

For each active item, update this section at the end of each work session so another agent can continue without repeating investigation. Record the goal, latest state and decisions, changed files, validation performed and results, blockers, and the next concrete action. Use this template:

### [Work item]

- **Goal:**
- **Latest state / decisions:**
- **Files changed:**
- **Validation:**
- **Blockers / next action:**

When an item is complete, move its outcome to **Done** and remove it from this section.

## Done

- 2026-12-06 Requirements 3–5: `tests/check_coverage.py` now measures and
  reports branch arcs beside the existing line metric, retaining the 90% line
  gate and adding an 85% branch gate (baseline 87.63%, 694/792; final
  88.92%, 706/794). `timeline <session_id> [--json]` reports prompts, model
  calls and tool calls chronologically; schema 10 preserves model-call status
  plus tool start/end/duration where sources provide it, with migration and
  focused Claude/Copilot tests. The README is now a concise install/quick-start
  index, with detailed material moved to focused `docs/setup.md`,
  `commands.md`, `schema.md`, `mcp.md`, `privacy-storage.md`,
  `troubleshooting.md` and `development.md` files while retaining useful
  anchors and cross-links. Validation: 222 telemetry tests pass at 96.66% line
  and 88.92% branch coverage; `compileall` and `git diff --check` pass. Ruff
  and mypy could not run because the environment denied installation of the
  declared dev tools; neither tool was already installed.
- 2026-12-06 Copilot reliability improvements: pinned OTLP-JSON and flat-SDK
  fixtures now cover supported token aliases and malformed-shape logging; the
  importer safely rejects primitive span entries. `doctor` prints the latest
  three bounded `errors.log` entries with remediation and the full path without
  changing hooks' best-effort exit-0 behavior. A credential-free parser test and
  an owner-authenticated Copilot routing smoke command verify model resolution,
  delegation and one stable final routing line.   Validation: 219 telemetry tests
  pass at 96.85% package line coverage; 47 router tests pass and generated files
  match `tiers.json`. The live Copilot call was not run because owner credentials
  are unavailable in this environment.
- 2.0.0 (2026-12-04): tokens only. Removed `prices.csv`, the override file, `prices`, `model-fit`, the routing baseline and every money column (schema 9 drops them; views version 2). Budgets are token caps (`*_tokens`); MCP `daily_usage`; `routing` compares measured tokens with unrouted Claude Code prompts; waste/alerts/dashboard/status line/summary/`pr-summary` in tokens. Tests updated across the suite; `test_prices.py` and the model-fit tests removed.
- 1.9.0 (2026-12-04): `model-fit` advisor, `pr-summary` (Markdown, trailer, JSON; MCP tools too), redaction corpus + fuzz tests and five new redaction patterns, bounded URL-credential regex. Tests: `tests/test_fit_pr.py`, `tests/test_redaction_corpus.py`.
- 1.8.0 (2026-12-04): recording off by default for new installs (`settings.DEFAULT_ENABLED`, `init` writes it; older installs with data keep recording; tests opt in via `tests/recording_on.py`); configurable `routing_baseline` (`routing --set-baseline`), routing-line parser accepts any effort word and alias model names (router 1.5 `tiers.json`). Tests: `tests/test_signals.py` `RoutingBaselineTests`.
- 1.7.0 (2026-12-04): `StopFailure` hook (schema 8, `prompts.error_type`, only the documented type is stored); dashboard daily spend and cache-hit charts (inline SVG), cache-hit/waste/alerts/failed-turn cards, cost per tool, waste, alerts and failed-turn tables; status line alert count and failed last turn. Tests: `tests/test_signals.py`.
- 1.6.0 (2026-12-04): versioned SQL views (schema 7, `db.VIEWS`, views version 1) and read-only `sql` (mode=ro, query_only, allow-list authorizer); budgets (`budget.py`: config.json `budget` / `repo_budgets` and `.prompt_telemetry.toml`, calendar periods, warn at 80%) in `budget`, status line, `doctor` and `summary`. Tests: `tests/test_budget_views.py`.
- 1.5.0 (2026-12-04): `off`/`on`/`status` with timestamped off periods (`settings.py`, `config.json`); `prompts.jsonl` fallback store when there is no sqlite3 module (`jsonl_store.py`, Claude Code only; `import jsonl`); `summary` md/json with `--auto` refresh (`summary.py`); `export --format md`; `tail` shows ids. Tests: `tests/test_storage.py`.
- 1.4.0 (2026-12-04): `feedback`, `stats --by session`, `--since/--until` (stats, tools, export), `tools`, `prices` and `prices.override.csv`; schema 6 stores tool names. Tests: `tests/test_quick_wins.py`.
- 1.3.1 (2026-12-04): price table verified against the official pricing page; 10 missing models added. Tests: `tests/test_prices.py`.
- 1.3.0 (2026-12-03): `show`, `export`, `prune` (`prompt_telemetry/manage.py`) and `statusline` (`prompt_telemetry/statusline.py`, read-only, ~30 ms, never fails). Tests: `tests/test_manage.py`.
- 1.2.0 (2026-12-03): `init --apply` (`prompt_telemetry/install.py`: safe merge with backup, atomic write, `CLAUDE_CONFIG_DIR` / `COPILOT_HOME`); JSON-validating `doctor`; Prompt Router tier tracking (`claude.ROUTE_RE`, schema v5 route columns, `insights.routing_savings`, `routing` CLI, `stats --by tier`, MCP `routing_savings`); unique fallback Claude prompt ids (fixes a flaky test). Tests: `tests/test_features.py`.
- 1.1.0 release prep (2026-12-03): `telemetry-release.yml` (tag `telemetry-v*`: version and changelog check, tests, build, GitHub Release); `CHANGELOG.md`; `docs/RELEASE.md`; CI pins ruff 0.16.9 and mypy 2.3.1; calendar-day windows for `stats`, `dashboard` and MCP `daily_spend` (`db.local_day_start`); MCP protocol version negotiation; 1-hour cache lifetime in `waste`. Tests: `tests/test_improvements.py`. Local wheel build and install checked.
- Review fixes (2026-12-03): `tail` hides `cph:` hook placeholders and requires `-n >= 1`; an async Claude `Stop` picks the prompt that was current when the hook fired and can close a prompt a racing `UserPromptSubmit` marked `aborted`; only the stopped prompt is closed; per-call `tool_uses` counts tool ids split across ingest batches; Copilot traces with no root span become `incomplete` after 10 minutes (a late root still sets the final status); the MCP server no longer truncates export files, `daily_spend` returns `ai_units`, and `serverInfo.version` and the package version both come from `prompt_telemetry.__version__`. Tests: `tests/test_review_fixes.py`.
- Telemetry CI lint fix (2026-12-03): addressed Ruff I001 import-order errors in `tests/check_coverage.py` and `tests/test_mcp_server.py`, reported in Actions run 47196434824. Local Ruff verification was unavailable because Ruff is not installed and installing an external executable was not approved.
- Claude Code hook ingestion, transcript parsing, and subagent-call attribution.
- Copilot OpenTelemetry file import for CLI and VS Code Chat, including optional prompt-preview hooks.
- Shared SQLite storage for sessions, prompts, model calls, file offsets, tool calls, and Copilot span cross-checks.
- Incremental and idempotent imports, prompt total recomputation, and token reporting (money figures removed in 2.0.0).
- Privacy controls for redacted previews, capture-off mode, local-only storage, and restrictive file permissions.
- CLI commands for setup, hooks, Copilot import, stats, tail, rescan, and diagnostics.
- Stdio MCP server with daily spend, turn summary, tool statistics, and feedback tools.
- Self-contained local HTML dashboard with spend by day/repo/model, latency percentiles, and recorded tool failure rates; validated by the full `python -m unittest discover -s tests` suite.
- Automated tests covering ingestion, CLI/reporting, and MCP behavior.
- README refresh (2026-12-02): documents the MCP tool reference, automatic DB/price upgrades, partial cost (`cost_incomplete`), prompt `status` values incl. `session_ended`, owner-only file modes, expanded redaction coverage, Copilot file retention, the `meta` helper table, and the dev/CI workflow. Claims were checked against the code; docs only.
- Waste detector and anomaly alerts (2026-12-01): new `insights.py` with `find_waste` and `find_anomalies`; CLI `waste` and `alerts` (`--json`, `alerts --exit-code`) and MCP tools `waste_report` and `anomaly_alerts`. Waste: cache *rebuilds* (non-first main-thread call, cache write >= 20k tokens, read share < 20%) with an estimated cache-write premium from `prices.csv`, split into after-idle (> 300 s) vs while-cache-live, plus `write_heavy` prompts (3+ calls, 50k+ written, writes > reads); subagent calls excluded. Alerts: per-client p95 baseline over the prior 30 days (window excluded), factor 3, floors of USD 0.25 and 25 calls, skips metrics with < 20 baseline samples. Heuristic thresholds are module constants in `insights.py`; they are untuned against real data. 71 tests pass on Python 3.11 and 3.13; `ruff` and `mypy` clean. Files: `insights.py`, `report.py`, `cli.py`, `mcp_server.py`, `README.md`, `tests/test_insights.py`.
- Review batch 3 (2026-12-01): removed the import-time `os.umask(0o077)` from `db.py`; the DB, `errors.log` and the new `hash_salt` file are now created `0600` via `os.open`, so permissions no longer depend on (or alter) the process umask; `stats --days` rejects values below 1; redaction covers quoted `password`/`token` values with spaces and `AIza`, `xox*`, `npm_`, Stripe and GitLab tokens; prompt hashes are HMAC-SHA256 keyed by a per-install salt (falls back to plain SHA-256 if the data dir is unwritable; hashes stored before this change are not rewritten, so they won't match new ones); Claude `SessionEnd` marks still-open prompts `session_ended`, which a late async `Stop` can still promote to `done`; the dynamic `setattr` test registration is now explicit class attributes. 53 tests pass on Python 3.11/3.12/3.13; `ruff` and `mypy` are clean. Files: `db.py`, `redact.py`, `claude.py`, `cli.py`, `README.md`, `tests/test_batch3.py`, `tests/test_prompt_telemetry.py`.
- Review batch 2 (2026-12-01): `prompts.cost_usd` is now the sum over priced calls (NULL only when none is priced) and the new `cost_incomplete` flag marks prompts with unpriced calls (schema v3; existing prompts are recomputed on upgrade; `stats`, dashboard and MCP report the flag); `prices._cache` keeps a strong reference and checks connection identity, so a recycled `id()` can't serve stale rows; MCP `daily_spend`/`turn_summary` now use local-time days and the `stats` window, exclude pending `cph:%` rows, and import new Copilot telemetry (throttled, 1 s budget) before answering; Copilot retention truncation only touches files quiet for 60 s and re-checks size/mtime/inode immediately before truncating (a microsecond window remains, since the exporter is not coordinated); added `.github/workflows/ci.yml` (tests on 3.11/3.12/3.13, ruff, mypy), `[tool.ruff]`/`[tool.mypy]` config and a `dev` extras group. Found by ruff: `dashboard.py` used a backslash inside an f-string expression, a `SyntaxError` on Python 3.11 that made the dashboard module unimportable there (fixed; the empty-table `colspan` and "None unpriced" display were fixed with it). 45 tests pass on 3.11, 3.12 and 3.13; `ruff check` and `mypy` are clean. Files: `db.py`, `prices.py`, `mcp_server.py`, `copilot.py`, `report.py`, `dashboard.py`, `pyproject.toml`, `.github/workflows/ci.yml`, `tests/test_batch2.py`.
- Review batch 1 (2026-12-01): `db.to_ns` parsed ISO strings via float timestamps and could lose 1 ms, which made `test_claude_flow` flaky (about 1 in 3 runs) and could misattribute tokens to the previous prompt; it now uses integer math. Also added a `rowid` tiebreaker in `claude.prompt_for_ts`/`_current_prompt`; git branch names keep slashes (`feature/x`); `PRAGMA user_version` schema versioning plus a `meta` table that stores the `prices.csv` hash, so existing DBs migrate and reload/reprice shipped prices on connect; MCP server hardened (non-object requests, notifications get no reply, `ping`, tool execution errors returned as `isError` results, unexpected exceptions no longer kill the server). 36 tests pass; 60 consecutive suite runs had 0 failures. Files: `db.py`, `claude.py`, `prices.py`, `mcp_server.py`, `tests/`.

## Future Work

- Investigate whether the VS Code Copilot CLI harness supports a file exporter.
- Consider a Claude `StopFailure` hook and a dedicated feedback-rating CLI command.
- Consider richer subagent views or a worker/raw-events pipeline if usage needs outgrow the current local workflow.
- Consider stronger redaction, database encryption, or automated retention controls if the privacy requirements expand.
- Revisit an OTLP receiver only if team aggregation becomes a requirement; the current local file-exporter design does not need one.
