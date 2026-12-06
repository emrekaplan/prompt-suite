# Prompt Telemetry

Python 3.11+, stdlib only. Nothing listens on a port and nothing leaves the machine.

## About

**Prompt Telemetry** (CLI: `prompt_telemetry`) is Prompt Suite's local-first usage-tracking feature for AI coding assistants. It records usage for each prompt you send to Claude Code or GitHub Copilot (CLI and VS Code Chat) in a single SQLite database. This lets you see where tokens and time go without a hosted service. Tokens are the only usage metric: there are no prices or money estimates.

- **Collection:** Claude Code hooks and Copilot OpenTelemetry file exports feed one shared schema.
- **Per-prompt metrics:** tokens (input, output, cache reads and writes), Copilot AI units, latency, model, repo, and tool-call count.
- **Reporting:** built-in `stats` and `tail` commands summarise usage, while `dashboard` generates a self-contained local HTML report.
- **Insights:** `waste` finds avoidable prompt-cache rebuilds, and `alerts` flags prompts far above your own token or tool-call baseline.
- **MCP:** `prompt_telemetry mcp` exposes the same data to MCP clients over stdio (local, read-only except for feedback ratings).
- **Privacy:** no network listeners and no uploads. Prompt previews are redacted and truncated, and capture can be turned off so only a hash is stored.
- **Lightweight:** Python 3.11+, standard library only.

## Install

Requirements: Python 3.11 or newer (tested on 3.11, 3.12 and 3.13). The tool has no dependencies. It uses the `sqlite3` module that ships with Python, which must link SQLite 3.25 or newer (any current Python does; `prompt_telemetry doctor` checks it); without the module, see [No SQLite](#no-sqlite).

Platforms: **Linux, macOS and Windows** (CI runs the tests on all three).

| | Linux / macOS | Windows |
|---|---|---|
| Data folder | `~/.local/share/prompt_telemetry` | `%LOCALAPPDATA%\prompt_telemetry` |
| Privacy of the files | Owner-only modes (`0600` files, `0700` folders) | Your user profile's ACLs (other users can't read it) |
| `prompt_telemetry` on `PATH` (uv) | `~/.local/bin` | `%USERPROFILE%\.local\bin` (run `uv tool update-shell` once) |
| Find the full path | `which prompt_telemetry` | `where.exe prompt_telemetry` |

`PROMPT_TELEMETRY_HOME` overrides the data folder on every platform.

SQLite version by Python source (typical versions; `prompt_telemetry doctor` prints yours):

| Python 3.11+ from | Python | SQLite linked | Works | Database upgrade |
|---|---|---|---|---|
| uv (`uv python install`) | 3.11 – 3.13 | 3.53 (own copy) | ✅ | in place |
| python.org installer (macOS, Windows) | 3.11 – 3.13 | own copy, 3.39+ | ✅ | in place |
| Homebrew (`brew install python`) | 3.11 – 3.13 | Homebrew's, current | ✅ | in place |
| Ubuntu 24.04 / Debian 13 | 3.12 / 3.13 | 3.45 / 3.46 | ✅ | in place |
| Debian 12 | 3.11 | 3.40 | ✅ | in place |
| Amazon Linux 2023 (`python3.11` package) | 3.11 | 3.40 | ✅ | in place |
| RHEL 9 and clones (`python3.11`/`python3.12`) | 3.11 / 3.12 | 3.34 | ✅ | table rebuild |
| Ubuntu 22.04 / 20.04 (deadsnakes PPA) | 3.11+ | 3.37 / 3.31 | ✅ | in place / table rebuild |
| RHEL 8 and clones (`python3.11`/`python3.12`) | 3.11 / 3.12 | 3.26 | ✅ | table rebuild |
| A build linking SQLite older than 3.25 | any | < 3.25 | ❌ `doctor` warns | — |

- **Minimum: SQLite 3.25** (UPSERT needs 3.24, window functions 3.25).
- **3.35+** drops legacy money columns in place; older SQLite versions rebuild those two tables instead (same result).
- Distro Pythons link the system SQLite, so a distro row shows that release's SQLite. uv and python.org Pythons ship their own.
- No `sqlite3` module at all (some pyenv builds): see [No SQLite](#no-sqlite).

1. Get the package, either:
   - **Release:** download `prompt_telemetry-<suite-version>-py3-none-any.whl` from the [Prompt Suite release](https://github.com/emrekaplan/prompt_suite/releases/latest), or
   - **Source:** `git clone https://github.com/emrekaplan/prompt_suite.git` and use its `telemetry/` folder.
2. Install it as a command-line tool, with [uv](https://docs.astral.sh/uv/) (recommended) or pip:

   ```sh
   uv tool install ./prompt_telemetry-<suite-version>-py3-none-any.whl   # release wheel
   uv tool install ./prompt_suite/modules/telemetry                        # or from source
   pip install ./prompt_suite/modules/telemetry                            # or with pip
   ```

3. Check that it is on your `PATH`: `prompt_telemetry --help`. Hooks and the status line call it by name, so it must resolve in the environment your editor or terminal starts.

## Set up

### 1. Create the database and hooks

```sh
prompt_telemetry init --apply     # creates the DB and writes the Claude Code and Copilot CLI hook config
prompt_telemetry on               # start recording (off by default)
```

- **Recording is off by default.** A new install records nothing until `prompt_telemetry on`; anything written before that (for example earlier turns of the current session) is skipped. An existing installation with recorded data keeps recording.

- Use `init --claude --apply` or `init --copilot --apply` to set up one client only.
- Plain `init` (no `--apply`) changes nothing: it creates the database and prints the snippets to paste yourself.

What `--apply` writes:

- **Claude Code:** merges the five hooks (`UserPromptSubmit`, `Stop`, `StopFailure`, `SubagentStop`, `SessionEnd`) into `settings.json` in `$CLAUDE_CONFIG_DIR` (default `~/.claude`), at user level, not in a repo. Existing settings and hooks are kept; entries already present are not added twice.
- **Copilot CLI:** writes `hooks/prompt_telemetry.json` in `$COPILOT_HOME` (default `~/.copilot`). These hooks add prompt previews and trigger imports; the token data comes from the OTel export below.
- Before changing a file it saves a copy next to it (`*.bak-<time>`). It refuses to touch a file that is not valid JSON or whose `hooks` has an unexpected shape, and tells you to add the snippet by hand.
- It never edits your shell profile or VS Code settings (which allow comments, so they cannot be rewritten safely). Do steps 2 and 3 yourself.

### 2. Copilot CLI: turn on the OTel file export

Add to your shell profile (`~/.bashrc`, `~/.zshrc`, ...), then open a new terminal:

```sh
export COPILOT_OTEL_FILE_EXPORTER_PATH="$HOME/.local/share/prompt_telemetry/otel/copilot-cli.jsonl"
```

On Windows (PowerShell; it persists for new terminals):

```powershell
[Environment]::SetEnvironmentVariable("COPILOT_OTEL_FILE_EXPORTER_PATH", "$env:LOCALAPPDATA\prompt_telemetry\otel\copilot-cli.jsonl", "User")
```

Leave `COPILOT_OTEL_CAPTURE_CONTENT` unset or off. If you set `PROMPT_TELEMETRY_HOME`, use its `otel/` folder instead (`init --copilot` prints the exact path).

### 3. VS Code Copilot Chat: turn on the OTel file export

Add to your VS Code user `settings.json`, with the path `init --copilot` prints:

```json
{
  "github.copilot.chat.otel.enabled": true,
  "github.copilot.chat.otel.exporterType": "file",
  "github.copilot.chat.otel.outfile": "/home/<you>/.local/share/prompt_telemetry/otel/vscode.jsonl"
}
```

On macOS the path starts with `/Users/<you>/`; on Windows use `C:\\Users\\<you>\\AppData\\Local\\prompt_telemetry\\otel\\vscode.jsonl` (JSON needs doubled backslashes).

### 4. Optional: status line (Claude Code)

Add to `~/.claude/settings.json`:

```json
{ "statusLine": { "type": "command", "command": "prompt_telemetry statusline" } }
```

It prints, for example, `PT today 4.2M tok + 2.5 AIU · session 1.1M tok · last tier eco`. Extra parts appear when they apply:

- `⚠ 2 alerts`: today's prompts that `alerts` flags (far above your own p95 token or tool/model-call count).
- `last turn failed: rate_limit`: the session's latest turn ended on an API error (from the `StopFailure` hook).
- a budget warning (see [Budgets](#budgets)), or `PT off` while recording is off.

- Today's tokens cover every recorded session and client (Copilot also adds its AI units), unlike Claude Code's own per-session readout.
- Figures update when a turn's `Stop` hook has imported it, so the running turn is not counted yet.
- It opens the database read-only, takes about 30 ms, and prints an empty line instead of an error. A blank line usually means `prompt_telemetry` is not on the `PATH` Claude Code sees: use the full path from `which prompt_telemetry` (`where.exe prompt_telemetry` on Windows).
- A settings file holds one `statusLine`. To keep an existing one, call both from a small script and point `command` at it; each command's output becomes its own line:

  ```sh
  #!/bin/sh
  input=$(cat)
  printf '%s' "$input" | your-existing-statusline
  printf '%s' "$input" | prompt_telemetry statusline
  ```

### 5. Optional: MCP server

Register `prompt_telemetry mcp` in your MCP client to query the data from a chat (see [MCP server](#mcp-server)).

### 6. Check the setup

```sh
prompt_telemetry doctor     # hooks, OTel files, recent errors, file permissions, budgets
```

Send one prompt in each client, then run `prompt_telemetry tail` to see it recorded.

## Upgrade and uninstall

- **Upgrade:** install the current Prompt Suite release over the existing installation (`uv tool install --force <wheel or folder>`, or `pip install --force-reinstall <wheel>`). Use the forced form when coming from telemetry 1.x/2.x: the suite numbering restarted at 1.0.0, so a plain upgrade sees the suite release as older and skips it. The database upgrades itself the next time any command or hook runs: the schema is versioned (`PRAGMA user_version`). The upgrade removes the price table and legacy money columns (`cost_usd` and related); token counts are kept. SQLite 3.35+ drops the columns in place; older SQLite rebuilds those tables instead.
- **Uninstall:** remove the prompt_telemetry hook entries from `~/.claude/settings.json`, delete `~/.copilot/hooks/prompt_telemetry.json`, the `statusLine` entry and the OTel settings, then run `uv tool uninstall prompt_telemetry` (or `pip uninstall prompt_telemetry`). Your data stays in the data folder (`~/.local/share/prompt_telemetry`, `%LOCALAPPDATA%\prompt_telemetry` on Windows, or `$PROMPT_TELEMETRY_HOME`) until you delete that folder.

## Commands

| Command | Purpose |
| --- | --- |
| `prompt_telemetry init [--claude] [--copilot] [--apply]` | Create DB, print config; `--apply` writes the hook config (see [Set up](#1-create-the-database-and-hooks)) |
| `prompt_telemetry hook claude\|copilot [event]` | Hook entry points (stdin JSON; silent, always exit 0). The Copilot hooks pass the event name; without it, it is inferred from the payload. |
| `prompt_telemetry import copilot [file]` | Import new OTel lines |
| `prompt_telemetry import jsonl [file]` | Move prompts recorded without SQLite into the database (see [No SQLite](#no-sqlite)); safe to re-run |
| `prompt_telemetry budget [set\|clear] [--daily TOKENS] [--weekly TOKENS] [--monthly TOKENS] [--repo NAME] [--json] [--exit-code]` | Token caps overall or per repository (`2M`, `500K` and `2_000_000` work), and how much of each is used (see [Budgets](#budgets)) |
| `prompt_telemetry sql "<query>" [--format table\|csv\|json\|md]` | Read-only SQL over the database; use the [views](#sql-views) |
| `prompt_telemetry off` / `on` / `status` | Pause and resume recording, and show the state (see [Turning recording off](#turning-recording-off)) |
| `prompt_telemetry summary [--days 7] [--since DATE] [--until DATE] [--format md\|json] [-o file] [--auto md,json\|off]` | Readable Markdown or JSON summary (see [Summaries](#summaries)) |
| `prompt_telemetry stats [--days 7] [--since DATE] [--until DATE] [--by day\|repo\|model\|client\|tier\|session]` | Totals over whole local days (`--days 1` = today). `--since`/`--until` take local dates (`2026-12-01`, both inclusive) and override `--days`. `tier` groups by Prompt Router strategy and tier; `session` lists sessions newest first |
| `prompt_telemetry tools [--days 7] [--since DATE] [--until DATE] [--limit 30] [--json]` | Tool calls per tool and client: calls, failures, failure rate, prompts. Older records may not include tool names |
| `prompt_telemetry feedback <prompt_id\|last> <1-5> [--note TEXT] [--client C]` | Rate a prompt (`--clear` removes the rating). `last` is the latest prompt, of client `C` if given. Ratings show in `show`, `export` and the MCP tools |
| `prompt_telemetry tail [-n 20]` | Last prompts, with an id prefix to pass to `show` or `feedback` |
| `prompt_telemetry waste [--days 7] [--limit 20] [--json]` | Find avoidable cache rebuilds and write-heavy prompts, with the tokens rebuilt |
| `prompt_telemetry alerts [--days 1] [--baseline-days 30] [--factor 3] [--json] [--exit-code]` | Flag prompts whose token or tool/model-call count is far above your own p95 |
| `prompt_telemetry pr-summary [--repo R] [--branch B] [--days N] [--format md\|trailer\|json]` | AI usage on the current branch for a PR description or git trailer (see [PR usage summary](#pr-usage-summary)) |
| `prompt_telemetry routing [--days 7] [--json]` | Measured tokens per Prompt Router strategy and tier, against unrouted Claude Code prompts (see [Prompt Router tiers](#prompt-router-tiers)) |
| `prompt_telemetry dashboard [--days 7] [-o path]` | Generate a local HTML dashboard: totals, daily token and cache-hit charts, tokens per tool, cache waste, anomaly alerts and failed turns |
| `prompt_telemetry show <prompt_id> [--json]` | One prompt in detail: totals, route, rating, preview and every model call (an id prefix is enough if it is unique) |
| `prompt_telemetry export [--table prompts\|calls] [--format csv\|json\|md] [--days N] [--since DATE] [--until DATE] [--include-preview] [-o file]` | Export to CSV, JSON or Markdown tables. Previews are left out unless asked for; `-o` files are created `0600` |
| `prompt_telemetry prune --older-than DAYS [--yes] [--vacuum]` | Delete prompts older than DAYS, with their calls and empty sessions. Dry run unless `--yes` |
| `prompt_telemetry statusline` | One status-bar line: today's tokens, this session's tokens, last routed tier, alerts, a failed last turn, budget warnings (see [Set up](#4-optional-status-line-claude-code)) |
| `prompt_telemetry rescan --all` | Reset offsets and re-parse |
| `prompt_telemetry doctor` | Check hooks (parses the config and lists missing events), OTel files, recent `errors.log` failures, permissions and budgets |
| `prompt_telemetry mcp` | MCP server over stdio (see [MCP server](#mcp-server)) |

## Usage examples

Day to day, the hooks record everything; these commands read it back. Each one takes `--help`.

**Token usage**

```sh
prompt_telemetry stats                          # last 7 local days, one row per day
prompt_telemetry stats --days 1 --by model      # today, per model
prompt_telemetry stats --by session --days 3    # one row per session (with its repo), newest first
prompt_telemetry stats --since 2026-11-01 --until 2026-11-30 --by repo   # a calendar month, per repo
prompt_telemetry tail -n 10                     # the last 10 prompts
```

`--since` and `--until` take local dates and include both days; they replace `--days`. They also work on `tools` and `export`.

**One prompt in detail, and rating it**

```sh
prompt_telemetry tail -n 3                      # find the prompt id
prompt_telemetry show cc:3f2a                   # totals, route, rating, preview and every model call
prompt_telemetry feedback cc:3f2a 4 --note "good fix, one retry"
prompt_telemetry feedback last 2                # rate the most recent prompt
prompt_telemetry feedback last 5 --client copilot-cli
prompt_telemetry feedback cc:3f2a --clear       # remove a rating
```

Any unique start of a prompt id works. Ratings are 1 (bad) to 5 (good) and appear in `show`, `export` and the MCP tools.

**Tools**

```sh
prompt_telemetry tools                          # calls, failures, failure rate and prompts per tool
prompt_telemetry tools --days 30 --limit 10 --json
```

`fail_pct` counts only calls whose outcome was recorded. Older calls without tool names show as `(unnamed)` until `rescan --all` re-reads transcripts that still exist.

**Export and clean-up**

```sh
prompt_telemetry export --since 2026-11-01 -o november.csv          # prompts as CSV (file mode 0600)
prompt_telemetry export --table calls --format json --days 7         # model calls as JSON on stdout
prompt_telemetry prune --older-than 90                               # shows what would be deleted
prompt_telemetry prune --older-than 90 --yes --vacuum                # deletes it and compacts the file
```

## Dashboard

`dashboard` writes one self-contained HTML file. It has no server, no external assets and no network requests. The file is a snapshot of the database at the moment you ran the command.

**Run it**

```sh
prompt_telemetry dashboard                       # last 7 local days → dashboard.html in the data folder
prompt_telemetry dashboard --days 30             # a longer window
prompt_telemetry dashboard -o ~/usage.html       # write somewhere else
```

The command prints the file's full path. Open it in a browser:

```sh
open "$(prompt_telemetry dashboard | sed 's/^Dashboard written: //')"        # macOS
xdg-open "$(prompt_telemetry dashboard | sed 's/^Dashboard written: //')"    # Linux
```

On Windows, run `prompt_telemetry dashboard`, then `start "" "%LOCALAPPDATA%\prompt_telemetry\dashboard.html"`.

Default location: `~/.local/share/prompt_telemetry/dashboard.html` (`%LOCALAPPDATA%\prompt_telemetry\dashboard.html` on Windows, or under `$PROMPT_TELEMETRY_HOME`).

**Update the data**

Reloading the page in the browser does not fetch new data. To update the dashboard, run `prompt_telemetry dashboard` again, then reload the page.

The database itself fills up as you work, while recording is on (`prompt_telemetry status`):

- **Claude Code:** the hooks import each turn when it ends (`Stop`). A turn that is still running is not counted yet.
- **Copilot CLI and VS Code:** new lines in the OTel export files (set up in steps 2 and 3) are imported every time you run `dashboard` or another report. Copilot CLI hooks also import them during a session.

If something is missing, fill the gaps by hand, then regenerate:

```sh
prompt_telemetry import copilot          # import new Copilot OTel lines now
prompt_telemetry import jsonl            # move prompts recorded without SQLite into the database
prompt_telemetry rescan --all            # re-read every known transcript and OTel file from the start
prompt_telemetry doctor                  # if data still doesn't appear: check hooks, OTel files and recording state
prompt_telemetry dashboard
```

`rescan --all` is safe to re-run, but it only reads transcripts and OTel files that still exist.

**Keep it fresh automatically (optional)**

Regenerate it on a schedule and reload the browser tab when you want to look:

```sh
# Linux/macOS crontab (crontab -e): every 15 minutes. Use the full path from `which prompt_telemetry`.
*/15 * * * * /path/to/prompt_telemetry dashboard >/dev/null 2>&1
```

On Windows, use Task Scheduler with the full path from `where prompt_telemetry`:

```bat
schtasks /create /sc minute /mo 15 /tn prompt_telemetry_dashboard /tr "C:\path\to\prompt_telemetry.exe dashboard"
```

## Waste detector and anomaly alerts

The dashboard shows both: the rebuilt cache tokens and alert count as cards, the top findings as tables. The status line shows today's alert count.

- `waste` looks for **cache rebuilds**: a main-thread call that is not the session's first, writes at least 20k tokens of cache and reads back under 20% of it. It reports the tokens rebuilt. Rebuilds after more than 5 minutes idle are usually unavoidable; the `while_live` column counts rebuilds inside the cache lifetime, which point at something invalidating the cache. `write_heavy` marks prompts with 3+ calls that wrote 50k+ cache tokens and wrote more than they read. Subagent calls are excluded from rebuild detection because they keep their own cache.
- `alerts` compares recent prompts with your own history: the p95 of `total_tokens`, `tool_call_count` and `llm_call_count` per client over the `--baseline-days` before the window (the window itself is excluded). A prompt alerts when it exceeds `--factor` x p95 and an absolute floor (1M tokens, 25 calls). Metrics with fewer than 20 baseline prompts are skipped and listed, not guessed. `--exit-code` exits 1 when anything fires.
- Both use only stored token counts and timestamps; no prompt text is read. They are heuristics.

## PR usage summary

`pr-summary` reports the AI usage recorded on a repository branch, ready to paste into a pull request:

```sh
prompt_telemetry pr-summary                     # current repo and branch, Markdown
prompt_telemetry pr-summary --format trailer    # AI-Usage: 23 prompts, 4.2M tokens, claude-sonnet-5-5 +1
gh pr create --body "$(prompt_telemetry pr-summary)"
```

- It counts prompts, sessions, models, tokens, tool calls, failed turns, Prompt Router tiers and total tokens (plus AI units for Copilot). **No prompt text or preview is included.**
- Sessions are matched by the repository folder name and the branch they **started** on. A branch switched to mid-session is not seen; pass `--repo`/`--branch` to pick another, and `--days` to limit the window.
- `--format trailer` prints one `AI-Usage:` line for a commit message (`git commit --trailer "$(prompt_telemetry pr-summary --format trailer)"` with git 2.32+).
- Sharing is your choice: nothing is sent anywhere by the tool.

## MCP server

`prompt_telemetry mcp` speaks MCP over stdio and reads the same local database. Register it in your MCP client as a command server, for example:

```json
{ "mcpServers": { "prompt_telemetry": { "command": "prompt_telemetry", "args": ["mcp"] } } }
```

| Tool | Returns |
| --- | --- |
| `daily_usage` (`days`) | Prompts, total, input and output tokens and Copilot AI units per local-time day |
| `turn_summary` (`limit`, `include_preview`) | Recent prompts with tokens, AI units, latency and call counts; previews are opt-in |
| `tool_stats` | Recorded tool calls and prompts per client |
| `waste_report` (`days`, `limit`) | Same data as `prompt_telemetry waste` |
| `anomaly_alerts` (`days`, `baseline_days`, `factor`) | Same data as `prompt_telemetry alerts` |
| `routing_savings` (`days`) | Same data as `prompt_telemetry routing` |
| `pr_summary` (`repo`, `branch`, `days`) | Same data as `pr-summary`, plus its Markdown and trailer text |
| `record_feedback` (`prompt_id`, `score` 1-5, `note`) | The only write: stores a rating on a prompt |

Query results are capped at 200 rows, and `daily_usage` uses the same local-time days and window as `stats`. Before answering, the read tools import any new Copilot telemetry (at most every 5 seconds, with a 1 second budget and a 2 MiB read cap per export file). If a bounded read ends inside a JSONL record, that record is skipped through its next newline across later syncs and logged so following records can import. Invalid arguments come back as tool errors (`isError`) so the client can correct them.

## Turning recording off

Recording is off until you first run `prompt_telemetry on` (see [Set up](#1-create-the-database-and-hooks)).

```sh
prompt_telemetry off      # pause: hooks do nothing
prompt_telemetry status   # recording: off · storage: sqlite · summary: off
prompt_telemetry on       # resume
```

- The off period is saved in `config.json` in the data directory. Claude transcript entries and Copilot OTel spans timestamped inside it are skipped when those files are read later, so turning back on does not import what happened while off.
- Hooks stay installed; nothing else changes. The status line shows `PT off`.

## No SQLite

Some hand-built Pythons (for example pyenv without the SQLite headers) have no `sqlite3` module. The tool then records Claude Code prompts to `prompts.jsonl` in the data directory instead of failing. Nothing is downloaded or installed for you, because the tool makes no network requests.

- Works: `stats`, `tail`, `show`, `export`, `summary`, `budget`, `statusline`, `doctor`, `on`/`off`/`status`.
- Needs SQLite: Copilot telemetry (its OTel traces are joined in the database), `dashboard`, `waste`, `alerts`, `routing`, `tools`, `feedback`, `prune`, `rescan` and `mcp`. They exit with a message that says how to fix it.
- Fix: install a Python built with SQLite (`brew install python`, the python.org installer, or for pyenv install `libsqlite3-dev` / `sqlite-devel` and reinstall the version), reinstall the tool with it, then run `prompt_telemetry import jsonl`. The file is renamed to `prompts.jsonl.imported` afterwards.
- To use the JSONL store on purpose, set `PROMPT_TELEMETRY_STORE=jsonl` where hooks and commands run.

## Summaries

```sh
prompt_telemetry summary                      # Markdown, last 7 days, to stdout
prompt_telemetry summary --format json -o week.json
prompt_telemetry summary --auto md,json       # keep summary.md / summary.json up to date
prompt_telemetry summary --auto off
prompt_telemetry export --format md > prompts.md
```

- A summary has totals, tables by day, model, client and repo, and the 10 largest prompts by tokens. It never includes prompt previews.
- With `--auto`, the Stop hooks (Claude Code `Stop`, Copilot `agentStop`) rewrite the files at most every 10 minutes, covering the last 7 days. They are created `0600`.
- Works with either storage, so it is the easiest way to read the numbers without SQLite tools.

## Budgets

```sh
prompt_telemetry budget set --daily 2M --monthly 40M       # all usage
prompt_telemetry budget set --weekly 10M --repo my-service  # one repository (its folder name)
prompt_telemetry budget                                     # used / limit per period
prompt_telemetry budget set --daily 0                       # remove one limit
prompt_telemetry budget clear [--repo my-service]           # remove all limits of a scope
```

Or commit limits with the repository, in `.prompt_telemetry.toml` at its root (these win over `budget set --repo` for that repository):

```toml
[budget]
daily_tokens = 2_000_000
weekly_tokens = 10_000_000
monthly_tokens = 40_000_000
```

- Periods are local calendar periods: today, this week (from Monday) and this month.
- Usage is total tokens (input + output + cache reads + cache writes) over every client. Copilot AI units do not count against a budget.
- Repository limits count prompts whose session knows its folder: Claude Code, and Copilot CLI prompts joined to their hook. Copilot traces with no hook (for example VS Code Copilot Chat) have no repository, so they count toward overall limits only.
- Legacy `*_usd` keys are reported as a problem and ignored; set token limits instead.
- Warnings start at 80%:
  - The status line shows the budget closest to its limit, for example `⚠ daily 2.3M/2.0M tok` or `weekly budget 85%`. Repository limits apply to the folder Claude Code runs in.
  - `doctor` and `summary` list budgets too.
- `budget --exit-code` exits 1 when a budget is exceeded, for scripts and CI.
- Budgets warn; they never block a prompt.
- Without SQLite, budgets are read from `prompts.jsonl`.

## SQL views

The database has stable views for your own queries, in the `sqlite3` CLI, a notebook or a BI tool, or with `prompt_telemetry sql`:

| View | One row per |
|---|---|
| `v_prompts` | prompt, with repository, branch, local `day`, tokens (`total_tokens`), AI units, route and rating |
| `v_llm_calls` | model call, with repository, `day` and `ai_units` |
| `v_tool_calls` | tool call, with name, status, client and repository |
| `v_daily` | local day and client: prompts, input, output, cache and total tokens, AI units, average latency, failed prompts |

```sh
prompt_telemetry sql "SELECT repo, SUM(total_tokens) AS tokens FROM v_prompts WHERE day >= date('now', '-30 days') GROUP BY repo ORDER BY tokens DESC"
prompt_telemetry sql "SELECT * FROM v_daily ORDER BY day DESC LIMIT 14" --format md
```

- Views version 2 omits the legacy money columns. Within a major release, columns are only ever added, never renamed or removed; removals happen only in a major release. Query the views, not the tables, whose layout can change between releases.
- Prompt previews are not in the views.
- `sql` opens the database read-only and refuses writes, `ATTACH` and `PRAGMA`.

## Retention

`prune --older-than DAYS` is the only command that deletes telemetry. It does not touch the source files: `rescan --all` would import pruned prompts again from Claude transcripts and Copilot exports that are still on disk.

## Prompt Router tiers

If you use [Prompt Router](../router/), telemetry reads its routing line (`↳ <strategy> → <tier> · <model> · <effort> · <reason>`) from the final reply in the Claude Code transcript. It stores only the strategy, tier, effort and whether the prompt escalated, never the reply text. `routing` then shows the measured tokens per prompt for each tier (input including cache reads and writes, and output) and compares them with the average unrouted Claude Code prompt in the same window (finished prompts with at least one model call; at least 5 are needed). The router prints its own token estimate per reply; this adds measured tokens. The comparison is indicative only: routed and unrouted prompts are different tasks, so a negative saving for the `smart` tier is normal.

- Claude Code only: Copilot OTel exports carry no reply text while content capture is off.
- Older prompts may have no tier. `prompt_telemetry rescan --all` re-reads the transcripts and fills it in where they still exist.

## Notes

- Data dir: `$PROMPT_TELEMETRY_HOME`, else `~/.local/share/prompt_telemetry` (Linux, macOS) or `%LOCALAPPDATA%\prompt_telemetry` (Windows). Set `PROMPT_TELEMETRY_CAPTURE=off` (or `{"capture": "off"}` in `config.json`) to store only a prompt hash (HMAC-SHA256 keyed by a random per-install `hash_salt` file, so short prompts can't be confirmed by dictionary attack).
- Prompt previews are 200 chars, redacted before truncation. Redaction covers common API keys and tokens (Anthropic, OpenAI-style, GitHub, AWS, Google API keys and OAuth tokens, Slack tokens and webhooks, Hugging Face, npm, Stripe, GitLab), JWTs, bearer and basic `Authorization` headers, private keys, credentials in URLs, and `password`/`token`/`secret`/`api_key` assignments including quoted values. Answer text is never stored.
- The database, `errors.log` and `hash_salt` are created owner-only (`0600`) and the data directories `0700`, independent of your umask. `doctor` checks the database file modes and shows the latest three bounded error-log entries with the full log path and a next step. Reading failures, malformed OTel shapes and hook import failures are logged best-effort; diagnostics never make a hook fail the assistant session.
- Tokens are the only usage metric; the tool has no prices and computes no money figures. Copilot also reports AI units (`github.copilot.nano_aiu`), kept as a raw count.
- Prompt `status` is one of `open`, `done`, `aborted` (superseded by a newer prompt; a late `Stop` hook for that prompt can still finish it as `done`), `session_ended` (the Claude session ended while it was open; a late `Stop` hook can still finish it as `done`), `incomplete` (a Copilot trace whose root span never arrived within 10 minutes; a late root still sets its final status) or `error` (a failed Copilot turn).
- Copilot export files over 50 MB that are fully imported and have not been written to for 60 seconds are truncated after import, to bound disk use. This runs from `import`, the reports and the MCP read tools, not from hooks.
- Copilot `input_tokens` is assumed to include cached tokens and is normalized to the uncached remainder; verify on a recorded fixture.
- Besides the five planned tables there are three helpers: `tool_calls` (dedupes tool uses for idempotent re-imports), `otel_roots` (root-span totals for the cross-check, logged to `errors.log` on mismatch) and `meta` (small key/value settings such as the views version).
- `dashboard` writes a self-contained report under the local data directory by default. It has no external assets, listener, or network requests, and the file mode is `0600`.
- Dashboard tool failure rates use recorded outcomes from Copilot OTel spans and Claude `tool_result` records; older or incomplete records can remain unknown.

## Development

```sh
pip install -e ".[dev]"                  # ruff and mypy; the tool itself has no dependencies
python tests/check_coverage.py           # tests (stdlib unittest) and >90% package line coverage
ruff check .
mypy
```

Redaction is guarded by a corpus and fuzz test (`tests/redaction/corpus.json`, `tests/test_redaction_corpus.py`): every secret kind, generated at test time, in every context, must not survive `redact`, the 200-char preview, or a hook run into SQLite and `prompts.jsonl`; `keep` lines must pass unchanged, and large adversarial inputs must stay fast. Add a case there when a leak or a false positive is found. `REDACTION_FUZZ_SEED` and `REDACTION_FUZZ_ROUNDS` change the fuzz run.

GitHub Actions (`.github/workflows/telemetry-ci.yml`) runs the tests on Python 3.11, 3.12 and 3.13, plus `ruff` and `mypy`, on every pull request. Project context and the working backlog for contributors and AI agents are in `docs/ai/progress.md`. Release steps are in [`docs/RELEASE.md`](docs/RELEASE.md); changes are in [`CHANGELOG.md`](CHANGELOG.md).
