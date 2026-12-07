# Prompt Telemetry

Local-first usage telemetry for Claude Code and GitHub Copilot. Python 3.13+, standard library only; nothing listens on a port and nothing leaves the machine.

## About

`prompt-telemetry` records prompts, model calls, tool calls, tokens, Copilot AI units, latency and repository context in a local SQLite database. Prompt previews are redacted and optional. Reports include daily statistics, per-session timelines, tool outcomes, cache-waste insights, alerts and a self-contained dashboard. MCP clients can query the same local data over stdio.

Supported platforms: Linux, macOS and Windows. See [installation and setup](docs/setup.md) for platform paths, Python/SQLite requirements and client configuration.

## Install

Install the wheel from the latest Prompt Suite release or from this module:

```sh
uv tool install ./prompt_telemetry-<suite-version>-py3-none-any.whl
uv tool install ./prompt-suite/modules/telemetry    # from source
# or: pip install ./prompt-suite/modules/telemetry
```

Confirm the command is available with `prompt-telemetry --help`. Hooks and the status line must be able to find it on `PATH`.

## Quick start

```sh
prompt-telemetry init --apply
prompt-telemetry on
prompt-telemetry doctor
prompt-telemetry tail
prompt-telemetry timeline <session_id>
```

`init --apply` safely merges the Claude Code and Copilot CLI hooks with backups. Copilot OTel file export still needs the platform-specific shell or VS Code setting shown in [setup](docs/setup.md#2-copilot-cli-turn-on-the-otel-file-export).

## What is recorded (and what is not)

Telemetry records only AI tools that run **on this machine** and call the local hooks:

- **Recorded:** Claude Code (terminal, IDE extensions and the desktop app's Claude Code all read `~/.claude/settings.json` hooks) and GitHub Copilot CLI.
- **Not recorded:** claude.ai in the browser, the desktop app's plain chat, Claude Code on the web and other cloud or remote sessions (they do not read your local settings), Copilot in the browser or IDE chat that does not run the Copilot CLI hooks, and anything on another machine.
- **Copilot tokens** need `COPILOT_OTEL_FILE_EXPORTER_PATH`. Without it, Copilot prompts still appear (after about 10 minutes) but without token data.
- **30-second check:** run `claude -p "say hi"`, then `prompt-telemetry tail`. If it is empty, run `prompt-telemetry doctor`.

## Commands

| Task | Command |
|---|---|
| Usage totals | `stats [--days 7] [--by day\|repo\|model\|client\|tier\|session]` |
| Recent prompts (with user and time) | `tail [-n 20]` |
| Session events in time order | `timeline <session_id> [--json]` |
| One prompt in detail | `show <prompt_id> [--json]` |
| Tool outcomes | `tools [--days 7] [--json]` |
| Local HTML report | `dashboard [--days 7] [-o path]` |
| Export or manage data | `export`, `prune`, `rescan --all` |
| Inspect with SQL | `sql "SELECT ..." [--format table\|csv\|json\|md]` |

Run `prompt-telemetry <command> --help`. The complete [command and report reference](docs/commands.md) covers windows, output formats, summaries, budgets, insights, ratings and examples.

## Documentation

<a id="set-up"></a>
<a id="1-create-the-database-and-hooks"></a>
- **[Installation and setup](docs/setup.md):** platforms, Python/SQLite, hooks, Copilot OTel, status line, upgrade and uninstall.

<a id="usage-examples"></a>
<a id="dashboard"></a>
<a id="waste-detector-and-anomaly-alerts"></a>
<a id="pr-usage-summary"></a>
<a id="summaries"></a>
<a id="budgets"></a>
<a id="prompt-router-tiers"></a>
- **[Commands and reports](docs/commands.md):** command reference, examples, dashboard, insights, summaries, budgets and Prompt Router tiers.

<a id="sql-views"></a>
- **[Schema and SQL](docs/schema.md):** stable views, event columns and supported query examples.

<a id="mcp-server"></a>
- **[MCP server](docs/mcp.md):** registration and tool reference.

<a id="turning-recording-off"></a>
<a id="retention"></a>
<a id="notes"></a>
- **[Privacy and storage](docs/privacy-storage.md):** recording controls, redaction, local files, retention and status meanings.

<a id="no-sqlite"></a>
- **[Troubleshooting](docs/troubleshooting.md):** doctor, missing data and the JSONL fallback.

<a id="development"></a>
- **[Development](docs/development.md):** tests, line/branch coverage, linting and typing.

<a id="upgrade-and-uninstall"></a>
Release notes are in [`CHANGELOG.md`](CHANGELOG.md); contributor context is in [`docs/ai/progress.md`](docs/ai/progress.md).
