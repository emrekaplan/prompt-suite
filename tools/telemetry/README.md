# PromptSuite Telemetry

Local-first per-prompt token, latency, and tool-call telemetry for **Claude Code** and **GitHub Copilot CLI**, stored in local SQLite (`0600`). Python 3.10+, stdlib-only, runs on Linux, macOS, and Windows with no server and no outbound traffic.

Records only local Claude Code and Copilot CLI sessions that run through local hooks. Claude.ai web and cloud chats are not recorded.

## Usage

Every command runs as `python -m promptsuite_telemetry <command>`. Use the absolute interpreter path if `python` on your `PATH` is a different Python. Run `python -m promptsuite_telemetry --help` for the built-in list.

### Global flags

| Flag | Explanation |
|---|---|
| `-V`, `--version` | Print the app version and database schema version. |
| `--info` | Print versions, install and data locations, size, record counts, hooks and anchor state. Add `--json` for JSON. |

### Recording: `on`, `off`, `status`

Recording is **off** after install. Prompts sent while it is off are skipped and never backfilled.

```sh
python -m promptsuite_telemetry on                 # start recording
python -m promptsuite_telemetry off                # pause recording; hooks stay installed
python -m promptsuite_telemetry status [--json]    # show whether recording is on and which storage is used
```

### Reading usage

```sh
python -m promptsuite_telemetry tail [-n 20] [--json]               # recent prompts with tokens and latency
python -m promptsuite_telemetry stats [--days 7 | --since YYYY-MM-DD --until YYYY-MM-DD] --by day   # totals
python -m promptsuite_telemetry tools [--days 7] [--limit 30] [--json]   # tool calls per tool: count, failures, prompts
python -m promptsuite_telemetry show <prompt_id> [--json]           # one prompt in detail, with its model calls
python -m promptsuite_telemetry timeline <session_id> [--json]      # prompts, model calls and tools in one session
python -m promptsuite_telemetry sql "SELECT ..." [--format table|csv|json|md]   # read-only SQL on v_prompts, v_llm_calls, v_tool_calls, v_daily
```

- `<prompt_id>` and `<session_id>` accept a unique prefix. `show` also accepts `last`.
- `stats --by` takes `day` (default), `repo`, `model`, `client`, `session` or `user`.
- `--days N` counts today and the previous N-1 local days. `--since` and `--until` take local dates and override `--days`.

```sh
python -m promptsuite_telemetry stats --days 7 --by model
python -m promptsuite_telemetry tail -n 10 --json
python -m promptsuite_telemetry show last
python -m promptsuite_telemetry sql "SELECT model, SUM(input_tokens) FROM v_llm_calls GROUP BY model" --format md
```

### Ratings: `feedback`

```sh
python -m promptsuite_telemetry feedback <prompt_id|last> 4 --note "clear answer"   # rate 1 (bad) to 5 (good)
python -m promptsuite_telemetry feedback last --clear                               # remove the rating
```

`--client` limits the prompt lookup to `claude-code`, `copilot-cli` or `copilot-vscode`. Notes are at most 1000 characters. Ratings appear in `show`, `export` and the MCP tools.

### Reports and dashboards

```sh
python -m promptsuite_telemetry dashboard [--days 7] [-o report.html]     # self-contained static HTML report (default: dashboard.html in the data folder)
python -m promptsuite_telemetry summary [--days 7] [--format md|json] [-o file]   # readable summary without SQLite tools
python -m promptsuite_telemetry summary --auto md,json                    # keep summary.md / summary.json up to date after each turn (or: off)
python -m promptsuite_telemetry pr-summary [--repo NAME] [--branch NAME] [--days N] [--format md|trailer|json]   # AI usage for a PR description or git trailer
python -m promptsuite_telemetry export [--table prompts|calls] [--format csv|json|md] [--include-preview] [-o file]
python -m promptsuite_telemetry waste [--days 7] [--limit 20] [--json]    # avoidable cache rebuilds and write-heavy prompts
python -m promptsuite_telemetry alerts [--days 1] [--baseline-days 30] [--factor 3] [--json] [--exit-code]   # prompts far above your own baseline
```

- `export` writes prompts or model calls. Previews are off unless you pass `--include-preview`. `-o` writes the file with mode `0600`.
- `alerts --factor` sets the multiple of your baseline p95 that triggers an alert (default 3). `--exit-code` exits `1` when an alert fires, for scripts.

### Budgets

```sh
python -m promptsuite_telemetry budget [show] [--repo NAME] [--json]        # show current usage against limits
python -m promptsuite_telemetry budget set --daily 2M --monthly 40M        # set limits; --weekly is also available
python -m promptsuite_telemetry budget set --daily 0                        # 0 removes that limit
python -m promptsuite_telemetry budget clear                                # remove all limits
python -m promptsuite_telemetry budget show --exit-code                     # exit 1 when a budget is exceeded
```

Limits take plain numbers or `K`/`M` suffixes.

### Storage maintenance

```sh
python -m promptsuite_telemetry prune --older-than 90 --dry-run      # preview; the default without --yes
python -m promptsuite_telemetry prune --older-than 90 --yes --vacuum # delete and compact the database file
python -m promptsuite_telemetry rescan --all                         # reset read offsets and re-parse all transcripts
python -m promptsuite_telemetry import copilot [FILE]                # import Copilot OpenTelemetry token counts
python -m promptsuite_telemetry import jsonl                         # move legacy prompts.jsonl into SQLite
```

`rescan --all` is required; it has no partial form.

### Integrity: `verify`, `anchor`

Each stored prompt is sealed into a hash chain. The chain shows tampering inside the database, but a user with write access can rewrite the whole database, so the anchor copies the latest hash outside the data folder.

```sh
python -m promptsuite_telemetry verify [--strict]                    # check the chain and anchors; --strict also fails on pruned prompts
python -m promptsuite_telemetry anchor [now]                         # copy the latest chain hash to the anchor store (default action)
python -m promptsuite_telemetry anchor set --file anchors.jsonl      # append anchors to a file on a synced or shared drive
python -m promptsuite_telemetry anchor set --git /path/to/clone      # commit and push anchors to a separate local clone
python -m promptsuite_telemetry anchor show                          # print the stored anchors
python -m promptsuite_telemetry anchor clear                         # remove the anchor configuration
```

Run `anchor set` again after you upgrade so the anchors match the new schema.

### Health and setup

```sh
python -m promptsuite_telemetry init [--claude] [--copilot] [--apply]   # create the database; --apply merges hooks (with a backup)
python -m promptsuite_telemetry doctor [--json]                         # check hooks, OTel files, permissions and budgets
python -m promptsuite_telemetry statusline                              # one-line token summary for a Claude Code status bar (reads stdin JSON)
python -m promptsuite_telemetry uninstall [--claude] [--copilot] [--purge] [--yes]   # remove hooks and status line; --purge also deletes data
```

`init` without `--apply` only prints the config snippets. `--claude` or `--copilot` changes one host only. `uninstall --purge` asks you to type `DELETE` unless you pass `--yes`.

The internal entry points `hook claude|copilot` (hook stdin) and the stdio MCP server (`python -m promptsuite_telemetry mcp`) are called by the hosts, not by you. See [MCP](docs/mcp.md).

### VS Code

Copilot Chat in VS Code needs the OTel file export in VS Code's `settings.json` for token counts. The installer does not edit VS Code settings. `python -m promptsuite doctor` shows whether the key is set and prints the line to add. Steps: [setup](docs/setup.md#3-vs-code-copilot-chat-turn-on-the-otel-file-export).

### Configuration

- **Data folder:** `~/.local/share/promptsuite-telemetry` (`%LOCALAPPDATA%\promptsuite-telemetry` on Windows). Override with `PROMPTSUITE_TELEMETRY_HOME`.
- **Hide prompt previews:** set `PROMPTSUITE_TELEMETRY_CAPTURE=off` or `{"capture": "off"}` in `config.json`. Only a keyed HMAC hash is stored.
- **Stop recording for one process:** `PROMPTSUITE_TELEMETRY=0` (also `false`, `off`, `no`). Hooks in that process record nothing.
- **Copilot token counts:** need `COPILOT_OTEL_FILE_EXPORTER_PATH` or the VS Code OpenTelemetry settings. See [setup](docs/setup.md).

## Install, update, and uninstall

### Install

Easiest: `python scripts/install.py` (asks yes/no, installs every tool one by one; uv optional). No `.exe` launcher is created: hooks and commands run `python -m promptsuite_telemetry`, so they also work inside the Copilot CLI sandbox ([details](../shield/README.md#copilot-cli-sandbox-hook-failed-0x80070002)). By hand:

```sh
python -m pip install ./promptsuite_telemetry-<version>-py3-none-any.whl
python -m promptsuite_telemetry init --apply        # create the database and merge Claude Code and Copilot CLI hooks
python -m promptsuite_telemetry on && python -m promptsuite_telemetry doctor
```

Use `init --claude --apply` or `init --copilot --apply` to configure one host only.

### Update

```sh
python -m pip install --force-reinstall ./promptsuite_telemetry-<version>-py3-none-any.whl
python -m promptsuite_telemetry init --apply        # refresh hooks
```

The SQLite schema upgrades automatically on first run.

### Uninstall

Remove hooks first, then the package:

```sh
python -m promptsuite_telemetry uninstall                 # removes hooks and status line, keeps data
python -m promptsuite_telemetry uninstall --purge --yes   # also deletes the local database and data
python -m pip uninstall promptsuite-telemetry
```

Also unset `COPILOT_OTEL_FILE_EXPORTER_PATH` and remove any VS Code OpenTelemetry or MCP config you added.

## Docs

[Setup](docs/setup.md) · [Commands](docs/commands.md) · [Privacy & storage](docs/privacy-storage.md) · [Schema](docs/schema.md) · [MCP](docs/mcp.md) · [Integrity](docs/integrity.md) · [Troubleshooting](docs/troubleshooting.md) · [Development](docs/development.md) · [`CHANGELOG.md`](CHANGELOG.md)
