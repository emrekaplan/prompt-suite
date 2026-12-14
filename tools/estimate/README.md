# Prompt Estimate

Deterministic local **pre-flight full-turn token estimator** for **Claude Code** and **GitHub Copilot CLI**. It forecasts a turn before you send it (input split into cached vs fresh, plus a predicted output and tool-loop range) and learns from your own actuals. Zero LLM calls, no prompt text stored, Python 3.13+, stdlib-only, offline on Linux, macOS, and Windows.

Standalone by design: it does not read or write any other PromptSuite tool. It differs from `prompt-compact` (which shrinks outputs and pasted text) and `prompt-telemetry` (which records post-flight actuals). Units are **tokens and % of the context window only**; no dollar prices, because they drift as models change.

## Usage

```sh
prompt-estimate calculate "refactor @src/app.py" --effort high      # on-demand forecast (also: -f, --glob, --diff, --staged, stdin with "-")
prompt-estimate calculate "..." --max-tokens 40000 --max-context-pct 60 --json   # CI gate: exit 1 on breach
prompt-estimate context --host both --max-tokens 20000              # always-on context (CLAUDE.md, rules, skills, MCP est.)
prompt-estimate accuracy --days 30 --by task                        # predictions vs actuals (also: repo, host)
prompt-estimate calibration show|reset                              # learned token factor and output ranges
prompt-estimate stats [--days N] | tail --limit 10 [--json] | prune --older-than 90 [--dry-run]
```

A report shows input (cached and fresh), predicted output plus tool loops (low/mid/high), the projected turn total, and the projected % of the context window (default 200K). Anything marked `est.` (MCP server baselines, output ranges) is an estimate, not a measurement.

### On / Off

Hooks are **advisory only**: they never block, never add model context, and always exit 0. They install **off**.

```sh
prompt-estimate init --apply [--claude|--copilot] [--statusline]   # write hooks (dry-run without --apply)
prompt-estimate on && prompt-estimate doctor
prompt-estimate off                                                # env bypass: PROMPT_ESTIMATE=0
prompt-estimate status
```

- **Claude Code:** `UserPromptSubmit` shows a `systemMessage` banner and stores a pending prediction; `Stop` / `StopFailure` read real usage from `transcript_path` and calibrate.
- **Copilot CLI:** `userPromptSubmitted` stores a prediction; `agentStop` / `sessionEnd` calibrate only when `COPILOT_OTEL_FILE_EXPORTER_PATH` is set (read-only, own offset and inode tracking, never truncated). Otherwise shared multipliers are used.
- **Status line:** `init --statusline` adds `prompt-estimate statusline` only if you have no `statusLine`; an existing one is never replaced.

### Configuration

User-only config lives in `~/.local/share/prompt-estimate/config.json` (`%LOCALAPPDATA%\prompt-estimate` on Windows, or `PROMPT_ESTIMATE_HOME`). Repo dotfiles are never auto-loaded; `--config <file>` is an explicit, user-chosen file for CI.

```sh
prompt-estimate config show
prompt-estimate config preset relaxed|balanced|strict        # default: balanced
prompt-estimate config advisory warn|always|off              # default: warn
prompt-estimate config context-window 200000
prompt-estimate config warn-pct 70 | warn-turn 50000 | warn-input 15000   # or: default
prompt-estimate config repo my-repo preset strict
```

| Preset | Window | Context fill | Turn (mid) | Fresh input |
|---|---|---|---|---|
| relaxed | 200K | ≥85% | ≥100K | ≥30K |
| balanced (default) | 200K | ≥70% | ≥50K | ≥15K |
| strict | 200K | ≥55% | ≥25K | ≥8K |

### Privacy

- Data dir `0700`; `prompt-estimate.db` (SQLite WAL) and `errors.log` are `0600`.
- Sessions and prompts are stored only as keyed HMAC-SHA256 hashes next to numeric predictions and actuals. No prompt text, file contents, or secrets.
- File discovery stays inside the repo root (no `..`, no escaping symlinks), skips binaries, `.env*`, `*.pem`, `*.key`, and is byte-capped. MCP servers are counted from config and never spawned.

## Install, update, and uninstall

```sh
uv tool install ./prompt_estimate-<version>-py3-none-any.whl   # or: uv tool install ./tools/estimate (pip also works)
prompt-estimate init --apply && prompt-estimate on && prompt-estimate doctor
uv tool install --force ./prompt_estimate-<version>-py3-none-any.whl   # update, then re-run init --apply
prompt-estimate uninstall [--purge --yes]; uv tool uninstall prompt-estimate
```

## Docs

[How estimates work](docs/estimation.md) · [`CHANGELOG.md`](CHANGELOG.md)
