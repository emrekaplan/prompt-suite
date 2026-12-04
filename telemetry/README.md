# Prompt Telemetry

Python 3.11+, stdlib only. Nothing listens on a port and nothing leaves the machine.

## About

**Prompt Telemetry** (CLI: `prompt_telemetry`) is a local-first telemetry tool for AI coding assistants. It records usage for each prompt you send to Claude Code or GitHub Copilot (CLI and VS Code Chat) in a single SQLite database. This lets you see where tokens, spend, and time go without a hosted service.

- **Collection:** Claude Code hooks and Copilot OpenTelemetry file exports feed one shared schema.
- **Per-prompt metrics:** tokens (input, output, cached), estimated USD cost, latency, model, repo, and tool-call count.
- **Reporting:** built-in `stats` and `tail` commands summarise usage, while `dashboard` generates a self-contained local HTML report.
- **Insights:** `waste` finds avoidable prompt-cache rebuilds, and `alerts` flags prompts far above your own cost or tool-call baseline.
- **MCP:** `prompt_telemetry mcp` exposes the same data to MCP clients over stdio (local, read-only except for feedback ratings).
- **Privacy:** no network listeners and no uploads. Prompt previews are redacted and truncated, and capture can be turned off so only a hash is stored.
- **Lightweight:** Python 3.11+, standard library only.

## Install

Requirements: Python 3.11 or newer (tested on 3.11, 3.12 and 3.13). The tool has no dependencies. It uses the `sqlite3` module that ships with Python; without it, see [No SQLite](#no-sqlite).

1. Get the package, either:
   - **Release:** download `prompt_telemetry-<version>-py3-none-any.whl` from [Releases](https://github.com/emrekaplan/prompt_suite/releases), or
   - **Source:** `git clone https://github.com/emrekaplan/prompt_suite.git` and use its `telemetry/` folder.
2. Install it as a command-line tool, with [uv](https://docs.astral.sh/uv/) (recommended) or pip:

   ```sh
   uv tool install ./prompt_telemetry-<version>-py3-none-any.whl   # release wheel
   uv tool install ./prompt_suite/telemetry                        # or from source
   pip install ./prompt_suite/telemetry                            # or with pip
   ```

3. Check that it is on your `PATH`: `prompt_telemetry --help`. Hooks and the status line call it by name, so it must resolve in the environment your editor or terminal starts.

## Set up

### 1. Create the database and hooks

```sh
prompt_telemetry init --apply     # creates the DB and writes the Claude Code and Copilot CLI hook config
prompt_telemetry on               # start recording (off by default)
```

- **Recording is off by default.** A new install records nothing until `prompt_telemetry on`; anything written before that (for example earlier turns of the current session) is skipped. An install from before 1.8.0 (it already has data) keeps recording.

- Use `init --claude --apply` or `init --copilot --apply` to set up one client only.
- Plain `init` (no `--apply`) changes nothing: it creates the database and prints the snippets to paste yourself.

What `--apply` writes:

- **Claude Code:** merges the five hooks (`UserPromptSubmit`, `Stop`, `StopFailure`, `SubagentStop`, `SessionEnd`) into `settings.json` in `$CLAUDE_CONFIG_DIR` (default `~/.claude`), at user level, not in a repo. Existing settings and hooks are kept; entries already present are not added twice.
- **Copilot CLI:** writes `hooks/prompt_telemetry.json` in `$COPILOT_HOME` (default `~/.copilot`). These hooks add prompt previews and trigger imports; the token and cost data comes from the OTel export below.
- Before changing a file it saves a copy next to it (`*.bak-<time>`). It refuses to touch a file that is not valid JSON or whose `hooks` has an unexpected shape, and tells you to add the snippet by hand.
- It never edits your shell profile or VS Code settings (which allow comments, so they cannot be rewritten safely). Do steps 2 and 3 yourself.

### 2. Copilot CLI: turn on the OTel file export

Add to your shell profile (`~/.bashrc`, `~/.zshrc`, ...), then open a new terminal:

```sh
export COPILOT_OTEL_FILE_EXPORTER_PATH="$HOME/.local/share/prompt_telemetry/otel/copilot-cli.jsonl"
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

### 4. Optional: status line (Claude Code)

Add to `~/.claude/settings.json`:

```json
{ "statusLine": { "type": "command", "command": "prompt_telemetry statusline" } }
```

It prints, for example, `PT today $3.41 + 2.5 AIU · session $0.88 · last tier eco`. Extra parts appear when they apply:

- `⚠ 2 alerts`: today's prompts that `alerts` flags (far above your own p95 cost or tool/model-call count).
- `last turn failed: rate_limit`: the session's latest turn ended on an API error (from the `StopFailure` hook).
- a budget warning (see [Budgets](#budgets)), or `PT off` while recording is off.

- Today's spend covers every recorded session and client (Copilot in AI units), unlike Claude Code's own per-session cost.
- Figures update when a turn's `Stop` hook has imported it, so the running turn is not counted yet.
- It opens the database read-only, takes about 30 ms, and prints an empty line instead of an error. A blank line usually means `prompt_telemetry` is not on the `PATH` Claude Code sees: use the full path from `which prompt_telemetry`.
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
prompt_telemetry doctor     # hooks, OTel files, file permissions, unpriced models
```

Send one prompt in each client, then run `prompt_telemetry tail` to see it recorded.

## Upgrade and uninstall

- **Upgrade:** install the new version over the old one (`uv tool install --force <wheel or folder>`, or `pip install --upgrade ...`). The database upgrades itself the next time any command or hook runs: the schema is versioned (`PRAGMA user_version`), and a changed `prices.csv` reloads the price table and re-prices stored calls.
- **Uninstall:** remove the prompt_telemetry hook entries from `~/.claude/settings.json`, delete `~/.copilot/hooks/prompt_telemetry.json`, the `statusLine` entry and the OTel settings, then run `uv tool uninstall prompt_telemetry` (or `pip uninstall prompt_telemetry`). Your data stays in `~/.local/share/prompt_telemetry` (or `$PROMPT_TELEMETRY_HOME`) until you delete that folder.

## Commands

| Command | Purpose |
| --- | --- |
| `prompt_telemetry init [--claude] [--copilot] [--apply]` | Create DB, load `prices.csv`, print config; `--apply` writes the hook config (see [Set up](#1-create-the-database-and-hooks)) |
| `prompt_telemetry hook claude\|copilot [event]` | Hook entry points (stdin JSON; silent, always exit 0). The Copilot hooks pass the event name; without it, it is inferred from the payload. |
| `prompt_telemetry import copilot [file]` | Import new OTel lines |
| `prompt_telemetry import jsonl [file]` | Move prompts recorded without SQLite into the database (see [No SQLite](#no-sqlite)); safe to re-run |
| `prompt_telemetry budget [set\|clear] [--daily USD] [--weekly USD] [--monthly USD] [--repo NAME] [--json] [--exit-code]` | Spend caps overall or per repository, and how much of each is used (see [Budgets](#budgets)) |
| `prompt_telemetry sql "<query>" [--format table\|csv\|json\|md]` | Read-only SQL over the database; use the [views](#sql-views) |
| `prompt_telemetry off` / `on` / `status` | Pause and resume recording, and show the state (see [Turning recording off](#turning-recording-off)) |
| `prompt_telemetry summary [--days 7] [--since DATE] [--until DATE] [--format md\|json] [-o file] [--auto md,json\|off]` | Readable Markdown or JSON summary (see [Summaries](#summaries)) |
| `prompt_telemetry stats [--days 7] [--since DATE] [--until DATE] [--by day\|repo\|model\|client\|tier\|session]` | Totals over whole local days (`--days 1` = today). `--since`/`--until` take local dates (`2026-12-01`, both inclusive) and override `--days`. `tier` groups by Prompt Router strategy and tier; `session` lists sessions newest first |
| `prompt_telemetry tools [--days 7] [--since DATE] [--until DATE] [--limit 30] [--json]` | Tool calls per tool and client: calls, failures, failure rate, prompts. Names are recorded from 1.4.0 on |
| `prompt_telemetry feedback <prompt_id\|last> <1-5> [--note TEXT] [--client C]` | Rate a prompt (`--clear` removes the rating). `last` is the latest prompt, of client `C` if given. Ratings show in `show`, `export` and the MCP tools |
| `prompt_telemetry prices [model]` | The price table in use, or the row and rates one model gets (see [Custom prices](#custom-prices)) |
| `prompt_telemetry tail [-n 20]` | Last prompts, with an id prefix to pass to `show` or `feedback` |
| `prompt_telemetry waste [--days 7] [--limit 20] [--json]` | Find avoidable cache rebuilds and write-heavy prompts, with estimated cost |
| `prompt_telemetry alerts [--days 1] [--baseline-days 30] [--factor 3] [--json] [--exit-code]` | Flag prompts whose cost or tool/model-call count is far above your own p95 |
| `prompt_telemetry model-fit [--days 30] [--max-output 1500] [--max-tools 2] [--to MODELS] [--json]` | Small Claude Code turns run on a pricier model, re-priced at the newest Sonnet and Haiku (see [Model-fit advisor](#model-fit-advisor)) |
| `prompt_telemetry pr-summary [--repo R] [--branch B] [--days N] [--format md\|trailer\|json]` | AI usage on the current branch for a PR description or git trailer (see [PR usage summary](#pr-usage-summary)) |
| `prompt_telemetry routing [--days 7] [--baseline MODEL] [--json]` | Measured cost per Prompt Router strategy and tier, against the same tokens at the baseline model's prices |
| `prompt_telemetry routing --set-baseline MODEL` | Save the default baseline in `config.json` (`""` restores `claude-opus-5-5`) |
| `prompt_telemetry dashboard [--days 7] [-o path]` | Generate a local HTML dashboard: totals, daily spend and cache-hit charts, cost per tool, cache waste, anomaly alerts and failed turns |
| `prompt_telemetry show <prompt_id> [--json]` | One prompt in detail: totals, route, rating, preview and every model call (an id prefix is enough if it is unique) |
| `prompt_telemetry export [--table prompts\|calls] [--format csv\|json\|md] [--days N] [--since DATE] [--until DATE] [--include-preview] [-o file]` | Export to CSV, JSON or Markdown tables. Previews are left out unless asked for; `-o` files are created `0600` |
| `prompt_telemetry prune --older-than DAYS [--yes] [--vacuum]` | Delete prompts older than DAYS, with their calls and empty sessions. Dry run unless `--yes` |
| `prompt_telemetry statusline` | One status-bar line: today's spend, this session's spend, last routed tier, alerts, a failed last turn, budget warnings (see [Set up](#4-optional-status-line-claude-code)) |
| `prompt_telemetry rescan --all` | Reset offsets, re-parse, reprice |
| `prompt_telemetry doctor` | Check hooks (parses the config and lists missing events), OTel files, permissions, unpriced models |
| `prompt_telemetry mcp` | MCP server over stdio (see [MCP server](#mcp-server)) |

## Usage examples

Day to day, the hooks record everything; these commands read it back. Each one takes `--help`.

**Spend and usage**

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

`fail_pct` counts only calls whose outcome was recorded. Tool names are stored from 1.4.0 on; older calls show as `(unnamed)` until `rescan --all` re-reads transcripts that still exist.

**Prices**

```sh
prompt_telemetry prices                         # the table in use and the override file path
prompt_telemetry prices claude-sonnet-5-5       # the row and rates this model gets
```

To change or add rates, see [Custom prices](#custom-prices).

**Export and clean-up**

```sh
prompt_telemetry export --since 2026-11-01 -o november.csv          # prompts as CSV (file mode 0600)
prompt_telemetry export --table calls --format json --days 7         # model calls as JSON on stdout
prompt_telemetry prune --older-than 90                               # shows what would be deleted
prompt_telemetry prune --older-than 90 --yes --vacuum                # deletes it and compacts the file
```

## Waste detector and anomaly alerts

The dashboard shows both: the estimated waste and alert count as cards, the top findings as tables. The status line shows today's alert count.

- `waste` looks for **cache rebuilds**: a main-thread call that is not the session's first, writes at least 20k tokens of cache and reads back under 20% of it. The estimate is the cache-write premium over a cache hit for those tokens (from `prices.csv`). Rebuilds after more than 5 minutes idle are usually unavoidable; the `while_live` column counts rebuilds inside the cache lifetime, which point at something invalidating the cache. `write_heavy` marks prompts with 3+ calls that wrote 50k+ cache tokens and wrote more than they read. Subagent calls are excluded from rebuild detection because they keep their own cache.
- `alerts` compares recent prompts with your own history: the p95 of `cost_usd`, `tool_call_count` and `llm_call_count` per client over the `--baseline-days` before the window (the window itself is excluded). A prompt alerts when it exceeds `--factor` x p95 and an absolute floor (USD 0.25, 25 calls). Metrics with fewer than 20 baseline prompts are skipped and listed, not guessed. `--exit-code` exits 1 when anything fires.
- Both use only stored token counts, timestamps and prices; no prompt text is read. They are heuristics, so treat the dollar figures as estimates.

## Model-fit advisor

`model-fit` finds small turns that ran on a pricier model and shows what the same tokens would have cost on a cheaper one.

```sh
prompt_telemetry model-fit                         # last 30 days, targets: newest priced Sonnet and Haiku
prompt_telemetry model-fit --to claude-sonnet-5-5  # one target
```

- A **small turn** finished normally (`done`) with at most `--max-output` output tokens (default 1500, all its calls) and `--max-tools` tool calls (default 2). Claude Code only, and only fully priced turns.
- A target counts only for turns whose model has a higher output price. Calls already at or below the target's price (for example a Haiku subagent) keep their own cost.
- The default targets are the newest Sonnet and Haiku in `prices.csv`, so no model id is hard-coded.
- **It is an estimate.** Each call's own tokens are re-priced; a smaller model may use more or fewer tokens and may not answer as well. Use it to find candidates (for example a Prompt Router strategy that sends more to eco), then check quality.

## PR usage summary

`pr-summary` reports the AI usage recorded on a repository branch, ready to paste into a pull request:

```sh
prompt_telemetry pr-summary                     # current repo and branch, Markdown
prompt_telemetry pr-summary --format trailer    # AI-Usage: 23 prompts, $3.41 est., claude-sonnet-5-5 +1
gh pr create --body "$(prompt_telemetry pr-summary)"
```

- It counts prompts, sessions, models, tokens, tool calls, failed turns, Prompt Router tiers and the estimated cost (USD for Claude Code, AI units for Copilot). **No prompt text or preview is included.**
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
| `daily_spend` (`days`) | Prompts, tokens and estimated USD per local-time day, plus how many prompts had unpriced calls |
| `turn_summary` (`limit`, `include_preview`) | Recent prompts with tokens, cost, latency and call counts; previews are opt-in |
| `tool_stats` | Recorded tool calls and prompts per client |
| `waste_report` (`days`, `limit`) | Same data as `prompt_telemetry waste` |
| `anomaly_alerts` (`days`, `baseline_days`, `factor`) | Same data as `prompt_telemetry alerts` |
| `routing_savings` (`days`, `baseline`) | Same data as `prompt_telemetry routing` |
| `model_fit` (`days`, `max_output`, `max_tools`) | Same data as `prompt_telemetry model-fit` |
| `pr_summary` (`repo`, `branch`, `days`) | Same data as `pr-summary`, plus its Markdown and trailer text |
| `record_feedback` (`prompt_id`, `score` 1-5, `note`) | The only write: stores a rating on a prompt |

Query results are capped at 200 rows, and `daily_spend` uses the same local-time days and window as `stats`. Before answering, the read tools import any new Copilot telemetry (at most every 5 seconds, with a 1 second budget and a 2 MiB read cap per export file). If a bounded read ends inside a JSONL record, that record is skipped through its next newline across later syncs and logged so following records can import. Invalid arguments come back as tool errors (`isError`) so the client can correct them.

## Custom prices

To price a model the shipped table lacks, or to use your own negotiated rates, create `prices.override.csv` in the data directory (`~/.local/share/prompt_telemetry`, or `$PROMPT_TELEMETRY_HOME`) with the same columns as [`prices.csv`](prompt_telemetry/prices.csv):

```csv
model_prefix,effective_from,min_prompt_tokens,in_per_m,out_per_m,cache_write_5m_per_m,cache_write_1h_per_m,cache_read_per_m
claude-sonnet-5-5,2026-01-01,0,1.80,9,2.25,3.60,0.09
```

- A row with the same `model_prefix`, `effective_from` and `min_prompt_tokens` as a shipped row replaces it; other rows are added.
- The next command or hook notices the change and re-prices every stored call. Deleting the file restores the shipped prices.
- A file that cannot be parsed is ignored (shipped prices stay in use) and the reason is written to `errors.log`.
- Check the result with `prompt_telemetry prices <model>`. Prices are never downloaded: the tool makes no network requests.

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

- Works: `stats`, `tail`, `show`, `export`, `summary`, `prices`, `statusline`, `doctor`, `on`/`off`/`status`.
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

- A summary has totals, tables by day, model, client and repo, and the 10 most expensive prompts. It never includes prompt previews.
- With `--auto`, the Stop hooks (Claude Code `Stop`, Copilot `agentStop`) rewrite the files at most every 10 minutes, covering the last 7 days. They are created `0600`.
- Works with either storage, so it is the easiest way to read the numbers without SQLite tools.

## Budgets

```sh
prompt_telemetry budget set --daily 5 --monthly 100        # all spend
prompt_telemetry budget set --weekly 20 --repo my-service   # one repository (its folder name)
prompt_telemetry budget                                     # spent / limit per period
prompt_telemetry budget set --daily 0                       # remove one limit
prompt_telemetry budget clear [--repo my-service]           # remove all limits of a scope
```

Or commit limits with the repository, in `.prompt_telemetry.toml` at its root (these win over `budget set --repo` for that repository):

```toml
[budget]
daily_usd = 5
weekly_usd = 20
monthly_usd = 60
```

- Periods are local calendar periods: today, this week (from Monday) and this month.
- Spend is the API-equivalent USD estimate, so Copilot prompts count only where they have a USD price.
- Warnings start at 80%:
  - The status line shows the budget closest to its limit, for example `⚠ daily $5.20/$5` or `weekly budget 85%`. Repository limits apply to the folder Claude Code runs in.
  - `doctor` and `summary` list budgets too.
- `budget --exit-code` exits 1 when a budget is exceeded, for scripts and CI.
- Budgets warn; they never block a prompt.
- Without SQLite, budgets are read from `prompts.jsonl`.

## SQL views

The database has stable views for your own queries, in the `sqlite3` CLI, a notebook or a BI tool, or with `prompt_telemetry sql`:

| View | One row per |
|---|---|
| `v_prompts` | prompt, with repository, branch, local `day`, tokens (`total_tokens`), cost, AI units, route and rating |
| `v_llm_calls` | model call, with repository, `day` and `ai_units` |
| `v_tool_calls` | tool call, with name, status, client and repository |
| `v_daily` | local day and client: prompts, USD, AI units, tokens, unpriced prompts, average latency |

```sh
prompt_telemetry sql "SELECT repo, ROUND(SUM(cost_usd), 2) AS usd FROM v_prompts WHERE day >= date('now', '-30 days') GROUP BY repo ORDER BY usd DESC"
prompt_telemetry sql "SELECT * FROM v_daily ORDER BY day DESC LIMIT 14" --format md
```

- Views version 1: columns are only ever added, never renamed or removed. A breaking change would get new view names. Query the views, not the tables, whose layout can change between releases.
- Prompt previews are not in the views.
- `sql` opens the database read-only and refuses writes, `ATTACH` and `PRAGMA`.

## Retention

`prune --older-than DAYS` is the only command that deletes telemetry. It does not touch the source files: `rescan --all` would import pruned prompts again from Claude transcripts and Copilot exports that are still on disk.

## Prompt Router tiers

If you use [Prompt Router](../router/), telemetry reads its routing line (`↳ <strategy> → <tier> · <model> · <effort> · <reason>`) from the final reply in the Claude Code transcript. It stores only the strategy, tier, effort and whether the prompt escalated, never the reply text. `routing` then compares the real cost of each tier with the same calls priced at a baseline model (default `claude-opus-5-5`; change it with `routing --set-baseline MODEL`, saved as `routing_baseline` in `config.json`). The router's own estimate counts tokens only (since router 1.5); this adds measured cost; the baseline is still an estimate, because a different model would not use exactly the same tokens.

- Claude Code only: Copilot OTel exports carry no reply text while content capture is off.
- Prompts recorded before 1.2.0 have no tier. `prompt_telemetry rescan --all` re-reads the transcripts and fills it in where they still exist.

## Notes

- Data dir: `$PROMPT_TELEMETRY_HOME` or `~/.local/share/prompt_telemetry`. Set `PROMPT_TELEMETRY_CAPTURE=off` (or `{"capture": "off"}` in `config.json`) to store only a prompt hash (HMAC-SHA256 keyed by a random per-install `hash_salt` file, so short prompts can't be confirmed by dictionary attack).
- Prompt previews are 200 chars, redacted before truncation. Redaction covers common API keys and tokens (Anthropic, OpenAI-style, GitHub, AWS, Google API keys and OAuth tokens, Slack tokens and webhooks, Hugging Face, npm, Stripe, GitLab), JWTs, bearer and basic `Authorization` headers, private keys, credentials in URLs, and `password`/`token`/`secret`/`api_key` assignments including quoted values. Answer text is never stored.
- The database, `errors.log` and `hash_salt` are created owner-only (`0600`) and the data directories `0700`, independent of your umask. `doctor` checks the database file modes.
- USD is API-equivalent (an estimate, not your bill). Copilot's primary cost is AI units (`github.copilot.nano_aiu`).
- A prompt's `cost_usd` sums its priced calls. If some calls use a model missing from `prices.csv`, the known part is kept and the prompt is flagged `cost_incomplete`; `stats`, the dashboard and the MCP tools report how many such prompts there are, and `doctor` names the unpriced models. A `prices.csv` shipped with an upgrade (or `rescan --all`) re-prices stored calls.
- Prompt `status` is one of `open`, `done`, `aborted` (superseded by a newer prompt; a late `Stop` hook for that prompt can still finish it as `done`), `session_ended` (the Claude session ended while it was open; a late `Stop` hook can still finish it as `done`), `incomplete` (a Copilot trace whose root span never arrived within 10 minutes; a late root still sets its final status) or `error` (a failed Copilot turn).
- Copilot export files over 50 MB that are fully imported and have not been written to for 60 seconds are truncated after import, to bound disk use. This runs from `import`, the reports and the MCP read tools, not from hooks.
- Copilot `input_tokens` is assumed to include cached tokens and is normalized to the uncached remainder; verify on a recorded fixture.
- Besides the five planned tables there are three helpers: `tool_calls` (dedupes tool uses for idempotent re-imports), `otel_roots` (root-span totals for the cross-check, logged to `errors.log` on mismatch) and `meta` (stores the `prices.csv` hash used to detect price updates).
- `dashboard` writes a self-contained report under the local data directory by default. It has no external assets, listener, or network requests, and the file mode is `0600`.
- Dashboard tool failure rates use recorded outcomes from Copilot OTel spans and Claude `tool_result` records; older or incomplete records can remain unknown.
- `prices.csv` holds Anthropic's first-party list prices, checked against the [official pricing page](https://platform.claude.com/docs/en/about-claude/pricing) on 2026-12-04. The longest matching prefix wins (`claude-opus-4` covers Opus 4 and 4.1; Opus 4.5 to 4.8 have their own rows; `claude-sonnet-4` covers every Sonnet 4.x). Not modelled: Batch API discounts, fast mode, US-only inference (1.1x), and partner prices on Bedrock and Vertex AI, so those calls show list price. `effective_from` dates are placeholders, not launch dates.

## Development

```sh
pip install -e ".[dev]"                  # ruff and mypy; the tool itself has no dependencies
python tests/check_coverage.py           # tests (stdlib unittest) and >90% package line coverage
ruff check .
mypy
```

Redaction is guarded by a corpus and fuzz test (`tests/redaction/corpus.json`, `tests/test_redaction_corpus.py`): every secret kind, generated at test time, in every context, must not survive `redact`, the 200-char preview, or a hook run into SQLite and `prompts.jsonl`; `keep` lines must pass unchanged, and large adversarial inputs must stay fast. Add a case there when a leak or a false positive is found. `REDACTION_FUZZ_SEED` and `REDACTION_FUZZ_ROUNDS` change the fuzz run.

GitHub Actions (`.github/workflows/telemetry-ci.yml`) runs the tests on Python 3.11, 3.12 and 3.13, plus `ruff` and `mypy`, on every pull request. Project context and the working backlog for contributors and AI agents are in `docs/ai/progress.md`. Release steps are in [`docs/RELEASE.md`](docs/RELEASE.md); changes are in [`CHANGELOG.md`](CHANGELOG.md).
