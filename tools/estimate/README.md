# PromptSuite Estimate

Deterministic local **pre-flight full-turn token estimator** for **Claude Code** and **GitHub Copilot CLI**. It forecasts a turn before you send it (input split into cached vs fresh, plus a predicted output and tool-loop range) and learns from your own actuals. Zero LLM calls, no prompt text stored, Python 3.13+, stdlib-only, offline on Linux, macOS, and Windows.

Standalone by design: it does not read or write any other PromptSuite tool. It differs from `promptsuite-compact` (which shrinks outputs and pasted text) and `promptsuite-telemetry` (which records post-flight actuals). Units are **tokens and % of the context window only**; there are no dollar prices, because they change as models change.

Every command runs as `python -m promptsuite_estimate <command>`.

## Usage

### Global flags

| Flag | Explanation |
|---|---|
| `-V`, `--version` | Print the version. |
| `--info` | Print install and data info. Add `--json` for JSON. |

### Forecasting: `calculate`

```sh
python -m promptsuite_estimate calculate "refactor @src/app.py" --effort high           # forecast a prompt
python -m promptsuite_estimate calculate "review this" --file src/app.py --glob "tests/*.py"
python -m promptsuite_estimate calculate --diff                  # include the working-tree git diff
python -m promptsuite_estimate calculate --staged --profile review --host copilot
git diff | python -m promptsuite_estimate calculate -             # read the prompt from stdin
python -m promptsuite_estimate calculate "..." --max-tokens 40000 --max-context-pct 60 --json   # CI gate: exit 1 on breach
```

| Option | Explanation |
|---|---|
| `text` | Prompt text, or `-` to read stdin. |
| `--file`, `-f` | Include a file. Repeatable. |
| `--glob` | Include files matching a glob. Repeatable. |
| `--staged` | Include the staged git diff. |
| `--diff` | Include the working-tree git diff. |
| `--profile` | Task class: `qa`, `edit`, `debug`, `review`, `refactor` or `plan`. |
| `--effort` | `low`, `medium` (default), `high`, `xhigh` or `max`. |
| `--host` | `claude` (default) or `copilot`. |
| `--max-tokens N` | Exit `1` when the projected turn exceeds N tokens. |
| `--max-context-pct P` | Exit `1` when the projected context fill exceeds P percent. |
| `--json`, `--config FILE`, `--cwd DIR` | JSON output; an explicit config file (never auto-discovered); the working directory. |

A report shows input (cached and fresh), predicted output plus tool loops (low, mid and high), the projected turn total, and the projected percentage of the context window (default 200K). Values marked `est.` are estimates, not measurements, for example MCP server baselines and output ranges.

### Always-on context: `context`

```sh
python -m promptsuite_estimate context [--host claude|copilot|both] [--max-tokens 20000] [--json]
```

Counts the context that loads every turn: `CLAUDE.md`, rules, skills and MCP server baselines. `--max-tokens` exits `1` when that total exceeds N. MCP servers are counted from config and never started.

### Accuracy and calibration: `accuracy`, `calibration`

```sh
python -m promptsuite_estimate accuracy [--days 30] [--by task|repo|host] [--json]   # predictions compared with actuals
python -m promptsuite_estimate calibration show [--json]                                # learned token factor and output ranges
python -m promptsuite_estimate calibration reset                                        # discard learned values
```

### Recording, history and maintenance

```sh
python -m promptsuite_estimate stats [--days N] [--json]               # count stored estimates
python -m promptsuite_estimate tail [-n 10] [--json]                   # recent estimates (--limit is the same option)
python -m promptsuite_estimate prune --older-than 90 [--dry-run]       # delete estimates older than N days; --dry-run changes nothing
```

### Hooks: `init`, `on`, `off`, `status`, `statusline`

Hooks are **advisory only**. They never block, never add model context, and always exit `0`. They install **off**.

```sh
python -m promptsuite_estimate init [--claude] [--copilot] [--statusline] [--apply]   # write hooks; dry run without --apply
python -m promptsuite_estimate on                                                      # enable advisories
python -m promptsuite_estimate off                                                     # disable (one-off bypass: PROMPTSUITE_ESTIMATE=0)
python -m promptsuite_estimate status [--json]                                         # enabled state and hooks
python -m promptsuite_estimate statusline                                              # one-line estimate for a Claude Code status line
```

- **Claude Code:** `UserPromptSubmit` shows a `systemMessage` banner and stores a pending prediction. `Stop` and `StopFailure` read real usage from `transcript_path` and calibrate.
- **Copilot CLI:** `userPromptSubmitted` stores a prediction. `agentStop` and `sessionEnd` calibrate only when `COPILOT_OTEL_FILE_EXPORTER_PATH` is set (read-only, own offset and inode tracking, never truncated). Otherwise shared multipliers are used.
- **Status line:** `init --statusline` adds `statusline` only when you have no `statusLine`. An existing one is never replaced.

### Configuration: `config`

User-only settings live in `~/.local/share/promptsuite-estimate/config.json` (`%LOCALAPPDATA%\promptsuite-estimate` on Windows, or `PROMPTSUITE_ESTIMATE_HOME`). Repository dotfiles are never loaded.

```sh
python -m promptsuite_estimate config show
python -m promptsuite_estimate config preset relaxed|balanced|strict      # default: balanced
python -m promptsuite_estimate config advisory warn|always|off            # default: warn
python -m promptsuite_estimate config context-window 200000               # window size in tokens
python -m promptsuite_estimate config warn-pct 70                         # warn at this context fill percentage
python -m promptsuite_estimate config warn-turn 50000                     # warn at this projected turn size in tokens
python -m promptsuite_estimate config warn-input 15000                    # warn at this fresh input size in tokens
python -m promptsuite_estimate config repo my-repo preset strict          # per-repo key and value
```

| Preset | Window | Context fill | Turn (mid) | Fresh input |
|---|---|---|---|---|
| relaxed | 200K | ≥85% | ≥100K | ≥30K |
| balanced (default) | 200K | ≥70% | ≥50K | ≥15K |
| strict | 200K | ≥55% | ≥25K | ≥8K |

### Privacy

- Data folder `0700`. `promptsuite-estimate.db` (SQLite WAL) and `errors.log` are `0600`.
- Sessions and prompts are stored only as keyed HMAC-SHA256 hashes, next to numeric predictions and actuals. No prompt text, file contents or secrets.
- File discovery stays inside the repository root (no `..`, no symlinks that escape it), skips binaries, `.env*`, `*.pem` and `*.key`, and is capped in bytes.

### Health: `doctor`

```sh
python -m promptsuite_estimate doctor [--json]
```

## Install, update, and uninstall

### Install

Easiest: `python scripts/install.py` (asks yes/no, installs every tool one by one; uv optional). No `.exe` launcher is created: hooks and commands run `python -m promptsuite_estimate`, so they also work inside the Copilot CLI sandbox ([details](../shield/README.md#copilot-cli-sandbox-hook-failed-0x80070002)). By hand:

```sh
python -m pip install ./promptsuite_estimate-<version>-py3-none-any.whl
python -m promptsuite_estimate init --apply && python -m promptsuite_estimate on && python -m promptsuite_estimate doctor
```

### Update

```sh
python -m pip install --force-reinstall ./promptsuite_estimate-<version>-py3-none-any.whl
python -m promptsuite_estimate init --apply         # refresh hooks
```

### Uninstall

```sh
python -m promptsuite_estimate uninstall [--claude] [--copilot]     # removes hooks, keeps data
python -m promptsuite_estimate uninstall --purge --yes              # also deletes local data
python -m pip uninstall promptsuite-estimate
```

## Docs

[How estimates work](docs/estimation.md) · [`CHANGELOG.md`](CHANGELOG.md)
