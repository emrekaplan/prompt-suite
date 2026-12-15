# Commands and reports

## Commands

| Command | Purpose |
| --- | --- |
| `python -m prompt_telemetry init [--claude] [--copilot] [--apply]` | Create DB, print config; `--apply` writes the hook config (see [Set up](setup.md#1-create-the-database-and-hooks)) |
| `python -m prompt_telemetry hook claude\|copilot [event]` | Hook entry points (stdin JSON; silent, always exit 0). The Copilot hooks pass the event name; without it, it is inferred from the payload. |
| `python -m prompt_telemetry import copilot [file]` | Import new OTel lines |
| `python -m prompt_telemetry import jsonl [file]` | Move prompts recorded without SQLite into the database (see [No SQLite](troubleshooting.md#no-sqlite)); safe to re-run |
| `python -m prompt_telemetry budget [set\|clear] [--daily TOKENS] [--weekly TOKENS] [--monthly TOKENS] [--repo NAME] [--json] [--exit-code]` | Token caps overall or per repository (`2M`, `500K` and `2_000_000` work), and how much of each is used (see [Budgets](commands.md#budgets)) |
| `python -m prompt_telemetry verify [--strict]` | Check the prompt hash chain and external anchors; exit 1 on tampering (see [tamper evidence](integrity.md)) |
| `python -m prompt_telemetry anchor [now\|set\|show\|clear] [--file PATH] [--git REPO]` | Copy the latest chain hash outside the data folder |
| `python -m prompt_telemetry sql "<query>" [--format table\|csv\|json\|md]` | Read-only SQL over the database; use the [views](schema.md#sql-views) |
| `python -m prompt_telemetry off` / `on` / `status` | Pause and resume recording, and show the state (see [Turning recording off](privacy-storage.md#turning-recording-off)) |
| `python -m prompt_telemetry summary [--days 7] [--since DATE] [--until DATE] [--format md\|json] [-o file] [--auto md,json\|off]` | Readable Markdown or JSON summary (see [Summaries](commands.md#summaries)) |
| `python -m prompt_telemetry stats [--days 7] [--since DATE] [--until DATE] [--by day\|repo\|model\|client\|tier\|session\|user]` | Totals over whole local days (`--days 1` = today). `--since`/`--until` take local dates (`2026-12-01`, both inclusive) and override `--days`. `tier` groups by Prompt Router strategy and tier; `session` lists sessions newest first; `user` groups by who ran the prompts |
| `python -m prompt_telemetry tools [--days 7] [--since DATE] [--until DATE] [--limit 30] [--json]` | Tool calls per tool and client: calls, failures, failure rate, prompts. Older records may not include tool names |
| `python -m prompt_telemetry feedback <prompt_id\|last> <1-5> [--note TEXT] [--client C]` | Rate a prompt (`--clear` removes the rating). `last` is the latest prompt, of client `C` if given. Ratings show in `show`, `export` and the MCP tools |
| `python -m prompt_telemetry tail [-n|--limit 20] [--json]` | Last prompts (`--json` prints a list of records), with an id prefix to pass to `show` or `feedback` |
| `python -m prompt_telemetry timeline <session_id> [--json]` | One session in chronological order: prompts, model calls and tool calls, with duration/status/error fields where recorded |
| `python -m prompt_telemetry waste [--days 7] [--limit 20] [--json]` | Find avoidable cache rebuilds and write-heavy prompts, with the tokens rebuilt |
| `python -m prompt_telemetry alerts [--days 1] [--baseline-days 30] [--factor 3] [--json] [--exit-code]` | Flag prompts whose token or tool/model-call count is far above your own p95 |
| `python -m prompt_telemetry pr-summary [--repo R] [--branch B] [--days N] [--format md\|trailer\|json]` | AI usage on the current branch for a PR description or git trailer (see [PR usage summary](commands.md#pr-usage-summary)) |
| `python -m prompt_telemetry routing [--days 7] [--json]` | Legacy: tokens per routing strategy and tier from transcripts written while the removed Prompt Router was in use (see [Routing tiers (legacy)](commands.md#routing-tiers-legacy)) |
| `python -m prompt_telemetry dashboard [--days 7] [-o path]` | Generate a local HTML dashboard: totals, daily token and cache-hit charts, tokens per tool, cache waste, anomaly alerts and failed turns |
| `python -m prompt_telemetry show <prompt_id> [--json]` | One prompt in detail: totals, route, rating, preview and every model call (an id prefix is enough if it is unique) |
| `python -m prompt_telemetry export [--table prompts\|calls] [--format csv\|json\|md] [--days N] [--since DATE] [--until DATE] [--include-preview] [-o file]` | Export to CSV, JSON or Markdown tables. Previews are left out unless asked for; `-o` files are created `0600` |
| `python -m prompt_telemetry prune --older-than DAYS [--yes | --dry-run] [--vacuum]` | Delete prompts older than DAYS, with their calls and empty sessions. Dry run unless `--yes`; `--dry-run` says so explicitly and cannot be combined with `--yes` |
| `python -m prompt_telemetry statusline` | One status-bar line: today's tokens, this session's tokens, last routed tier, alerts, a failed last turn, budget warnings (see [Set up](setup.md#4-optional-status-line-claude-code)) |
| `python -m prompt_telemetry rescan --all` | Reset offsets and re-parse |
| `python -m prompt_telemetry doctor` | Check hooks (parses the config and lists missing events), OTel files, recent `errors.log` failures, permissions and budgets |
| `python -m prompt_telemetry --version` | App version and database schema version (says if the database is missing or will upgrade on first use). Read-only |
| `python -m prompt_telemetry --info [--json]` | App and schema versions, install location (package, executable, Python), data folder, database path and size, record counts, first and last prompt, users and clients, which AI tool hooks are installed, anchor status. Read-only and fast: it does not verify the hash chain (use `verify`) |
| `python -m prompt_telemetry uninstall [--claude] [--copilot] [--purge [--yes]]` | Remove the hooks and status line from Claude Code and Copilot CLI (whichever are installed; other hooks are kept; backups are written). Data is kept; `--purge` also deletes it after you type `DELETE` and loses the audit evidence. Ends by telling you to run `python -m pip uninstall prompt-telemetry` |
| `python -m prompt_telemetry mcp` | MCP server over stdio (see [MCP server](mcp.md#mcp-server)) |

## Usage examples

Day to day, the hooks record everything; these commands read it back. Each one takes `--help`.

**Token usage**

```sh
python -m prompt_telemetry stats                          # last 7 local days, one row per day
python -m prompt_telemetry stats --days 1 --by model      # today, per model
python -m prompt_telemetry stats --by session --days 3    # one row per session (with its repo), newest first
python -m prompt_telemetry stats --since 2026-11-01 --until 2026-11-30 --by repo   # a calendar month, per repo
python -m prompt_telemetry tail -n 10                     # the last 10 prompts
```

`--since` and `--until` take local dates and include both days; they replace `--days`. They also work on `tools` and `export`.

**One prompt in detail, and rating it**

```sh
python -m prompt_telemetry tail -n 3                      # find the prompt id
python -m prompt_telemetry show cc:3f2a                   # totals, route, rating, preview and every model call
python -m prompt_telemetry feedback cc:3f2a 4 --note "good fix, one retry"
python -m prompt_telemetry feedback last 2                # rate the most recent prompt
python -m prompt_telemetry feedback last 5 --client copilot-cli
python -m prompt_telemetry feedback cc:3f2a --clear       # remove a rating
```

Any unique start of a prompt id works. Ratings are 1 (bad) to 5 (good) and appear in `show`, `export` and the MCP tools.

**One session in time order**

```sh
python -m prompt_telemetry stats --by session              # find the session id
python -m prompt_telemetry timeline 019b...               # unique prefix is enough
python -m prompt_telemetry timeline 019b... --json        # same data as structured JSON
```

The table starts with the session's client/repository, then lists each prompt, model call and tool call by timestamp. Model rows include token counts and Copilot AI units when available; tool and prompt rows include recorded status, latency and errors. Older rows that were stored before event timing was recorded are marked `*` and placed at their prompt's start.

**Tools**

```sh
python -m prompt_telemetry tools                          # calls, failures, failure rate and prompts per tool
python -m prompt_telemetry tools --days 30 --limit 10 --json
```

`fail_pct` counts only calls whose outcome was recorded. Older calls without tool names show as `(unnamed)` until `rescan --all` re-reads transcripts that still exist.

**Export and clean-up**

```sh
python -m prompt_telemetry export --since 2026-11-01 -o november.csv          # prompts as CSV (file mode 0600)
python -m prompt_telemetry export --table calls --format json --days 7         # model calls as JSON on stdout
python -m prompt_telemetry prune --older-than 90                               # shows what would be deleted
python -m prompt_telemetry prune --older-than 90 --yes --vacuum                # deletes it and compacts the file
```

## Dashboard

`dashboard` writes one self-contained HTML file. It has no server, no external assets and no network requests. The file is a snapshot of the database at the moment you ran the command.

**Run it**

```sh
python -m prompt_telemetry dashboard                       # last 7 local days → dashboard.html in the data folder
python -m prompt_telemetry dashboard --days 30             # a longer window
python -m prompt_telemetry dashboard -o ~/usage.html       # write somewhere else
```

The command prints the file's full path. Open it in a browser:

```sh
open "$(python -m prompt_telemetry dashboard | sed 's/^Dashboard written: //')"        # macOS
xdg-open "$(python -m prompt_telemetry dashboard | sed 's/^Dashboard written: //')"    # Linux
```

On Windows, run `python -m prompt_telemetry dashboard`, then `start "" "%LOCALAPPDATA%\prompt-telemetry\dashboard.html"`.

Default location: `~/.local/share/prompt-telemetry/dashboard.html` (`%LOCALAPPDATA%\prompt-telemetry\dashboard.html` on Windows, or under `$PROMPT_TELEMETRY_HOME`).

### Update the data

Reloading the page in the browser does not fetch new data. To update the dashboard, run `python -m prompt_telemetry dashboard` again, then reload the page.

The database itself fills up as you work, while recording is on (`python -m prompt_telemetry status`):

- **Claude Code:** the hooks import each turn when it ends (`Stop`). A turn that is still running is not counted yet.
- **Copilot CLI and VS Code:** new lines in the OTel export files (set up in steps 2 and 3) are imported every time you run `dashboard` or another report. Copilot CLI hooks also import them during a session.

If something is missing, fill the gaps by hand, then regenerate:

```sh
python -m prompt_telemetry import copilot          # import new Copilot OTel lines now
python -m prompt_telemetry import jsonl            # move prompts recorded without SQLite into the database
python -m prompt_telemetry rescan --all            # re-read every known transcript and OTel file from the start
python -m prompt_telemetry doctor                  # if data still doesn't appear: check hooks, OTel files and recording state
python -m prompt_telemetry dashboard
```

`rescan --all` is safe to re-run, but it only reads transcripts and OTel files that still exist.

**Keep it fresh automatically (optional)**

Regenerate it on a schedule and reload the browser tab when you want to look:

```sh
# Linux/macOS crontab (crontab -e): every 15 minutes. Use the full path of your Python (`python -c "import sys; print(sys.executable)"`).
*/15 * * * * /path/to/python -m prompt_telemetry dashboard >/dev/null 2>&1
```

On Windows, use Task Scheduler with the full path to your `python.exe` (from `py -3.13 -c "import sys; print(sys.executable)"`):

```bat
schtasks /create /sc minute /mo 15 /tn prompt_telemetry_dashboard /tr "C:\path\to\python.exe -m prompt_telemetry dashboard"
```

## Waste detector and anomaly alerts

The dashboard shows both: the rebuilt cache tokens and alert count as cards, the top findings as tables. The status line shows today's alert count.

- `waste` looks for **cache rebuilds**: a main-thread call that is not the session's first, writes at least 20k tokens of cache and reads back under 20% of it. It reports the tokens rebuilt. Rebuilds after more than 5 minutes idle are usually unavoidable; the `while_live` column counts rebuilds inside the cache lifetime, which point at something invalidating the cache. `write_heavy` marks prompts with 3+ calls that wrote 50k+ cache tokens and wrote more than they read. Subagent calls are excluded from rebuild detection because they keep their own cache.
- `alerts` compares recent prompts with your own history: the p95 of `total_tokens`, `tool_call_count` and `llm_call_count` per client over the `--baseline-days` before the window (the window itself is excluded). A prompt alerts when it exceeds `--factor` x p95 and an absolute floor (1M tokens, 25 calls). Metrics with fewer than 20 baseline prompts are skipped and listed, not guessed. `--exit-code` exits 1 when anything fires.
- Both use only stored token counts and timestamps; no prompt text is read. They are heuristics.

## PR usage summary

`pr-summary` reports the AI usage recorded on a repository branch, ready to paste into a pull request:

```sh
python -m prompt_telemetry pr-summary                     # current repo and branch, Markdown
python -m prompt_telemetry pr-summary --format trailer    # AI-Usage: 23 prompts, 4.2M tokens, claude-sonnet-5-5 +1
gh pr create --body "$(python -m prompt_telemetry pr-summary)"
```

- It counts prompts, sessions, models, tokens, tool calls, failed turns, routing tiers (legacy) and total tokens (plus AI units for Copilot). **No prompt text or preview is included.**
- Sessions are matched by the repository folder name and the branch they **started** on. A branch switched to mid-session is not seen; pass `--repo`/`--branch` to pick another, and `--days` to limit the window.
- `--format trailer` prints one `AI-Usage:` line for a commit message (`git commit --trailer "$(python -m prompt_telemetry pr-summary --format trailer)"` with git 2.32+).
- Sharing is your choice: nothing is sent anywhere by the tool.

## Summaries

```sh
python -m prompt_telemetry summary                      # Markdown, last 7 days, to stdout
python -m prompt_telemetry summary --format json -o week.json
python -m prompt_telemetry summary --auto md,json       # keep summary.md / summary.json up to date
python -m prompt_telemetry summary --auto off
python -m prompt_telemetry export --format md > prompts.md
```

- A summary has totals, tables by day, model, client and repo, and the 10 largest prompts by tokens. It never includes prompt previews.
- With `--auto`, the Stop hooks (Claude Code `Stop`, Copilot `agentStop`) rewrite the files at most every 10 minutes, covering the last 7 days. They are created `0600`.
- Works with either storage, so it is the easiest way to read the numbers without SQLite tools.

## Budgets

```sh
python -m prompt_telemetry budget set --daily 2M --monthly 40M       # all usage
python -m prompt_telemetry budget set --weekly 10M --repo my-service  # one repository (its folder name)
python -m prompt_telemetry budget                                     # used / limit per period
python -m prompt_telemetry budget set --daily 0                       # remove one limit
python -m prompt_telemetry budget clear [--repo my-service]           # remove all limits of a scope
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

## Routing tiers (legacy)

Prompt Router was removed from PromptSuite, but telemetry still reads its routing line (`↳ <strategy> → <tier> · <model> · <effort> · <reason>`) from the final reply in the Claude Code transcript. It stores only the strategy, tier, effort and whether the prompt escalated, never the reply text. `routing` then shows the measured tokens per prompt for each tier (input including cache reads and writes, and output) and compares them with the average unrouted Claude Code prompt in the same window (finished prompts with at least one model call; at least 5 are needed). The router prints its own token estimate per reply; this adds measured tokens. The comparison is indicative only: routed and unrouted prompts are different tasks, so a negative saving for the `smart` tier is normal.

- Claude Code only: Copilot OTel exports carry no reply text while content capture is off.
- Older prompts may have no tier. `python -m prompt_telemetry rescan --all` re-reads the transcripts and fills it in where they still exist.
