# Prompt Telemetry

Local-first per-prompt token, latency, tool-call, and router-tier telemetry for **Claude Code** and **GitHub Copilot**, stored in local SQLite (`0600`). Python 3.13+, stdlib-only, runs on Linux, macOS, and Windows with no server or outbound traffic.

## Usage

### Basics

```sh
prompt-telemetry tail [-n 20] [--json]                 # recent prompts with tokens and latency
prompt-telemetry stats --days 7 --by day              # totals (--by day|repo|model|client|tier|session|user)
prompt-telemetry timeline <session_id>                # chronological prompts, model calls, and tools
prompt-telemetry show <prompt_id>                     # full breakdown for one prompt
prompt-telemetry routing                              # measured tokens per Prompt Router tier vs. unrouted
prompt-telemetry dashboard [--days 7] [-o path]       # generate static self-contained HTML report
prompt-telemetry pr-summary                           # AI usage on the current branch for PR notes
prompt-telemetry doctor                               # check hooks, OTel files, permissions, and budgets
```

Records only local Claude Code and GitHub Copilot CLI sessions using local hooks (not web/cloud chats).

### On / Off

Recording is **off** by default. Prompts during off periods are skipped and never backfilled.

```sh
prompt-telemetry on                      # start recording
prompt-telemetry off                     # pause recording (hooks stay installed)
prompt-telemetry status [--json]           # show recording state and storage backend (doctor --json for checks)
```

### Configuration

- **Data folder:** `~/.local/share/prompt-telemetry` (`%LOCALAPPDATA%\prompt-telemetry` on Windows; override with `PROMPT_TELEMETRY_HOME`).
- **Disable prompt previews:** set `PROMPT_TELEMETRY_CAPTURE=off` or `{"capture": "off"}` in `config.json` (stores keyed HMAC hash only).
- **Stop recording for one process:** set `PROMPT_TELEMETRY=0` (also `false`, `off` or `no`, case-insensitive). Hooks then record nothing in that process.
- **Budgets & auto summaries:** `prompt-telemetry budget set --daily 2M --monthly 40M` (`budget clear`) and `prompt-telemetry summary --auto md,json|off`.
- **Copilot tokens, status line, MCP:** Copilot token counts require `COPILOT_OTEL_FILE_EXPORTER_PATH` (or VS Code OTel settings); optional Claude Code status line and stdio MCP server (`prompt-telemetry mcp`) are documented in [setup](docs/setup.md).

## Install, update, and uninstall

### Install

```sh
uv tool install ./prompt_telemetry-<version>-py3-none-any.whl   # or: uv tool install ./tools/telemetry (pip also works)
prompt-telemetry init --apply                                   # create DB + merge Claude Code and Copilot CLI hooks
prompt-telemetry on && prompt-telemetry doctor
```

Use `init --claude --apply` or `init --copilot --apply` to configure one host only.

### Update

```sh
uv tool install --force ./prompt_telemetry-<version>-py3-none-any.whl   # or: pip install --force-reinstall ...
prompt-telemetry init --apply                                           # refresh hooks safely
```

The SQLite schema upgrades automatically on first run; `--force` ensures upgrades across suite version renumbering.

### Uninstall

Remove hooks first, then uninstall the package:

```sh
prompt-telemetry uninstall               # removes Claude/Copilot hooks & status line, keeps data (--claude|--copilot)
prompt-telemetry uninstall --purge       # also deletes local DB/data (asks for DELETE; --yes skips)
uv tool uninstall prompt-telemetry       # or: pip uninstall prompt-telemetry
```

Manually unset `COPILOT_OTEL_FILE_EXPORTER_PATH` and remove any VS Code OTel or MCP config you added.

## Docs

[Setup](docs/setup.md) · [Commands](docs/commands.md) · [Privacy & storage](docs/privacy-storage.md) · [Schema](docs/schema.md) · [MCP](docs/mcp.md) · [Integrity](docs/integrity.md) · [Troubleshooting](docs/troubleshooting.md) · [Development](docs/development.md) · [`CHANGELOG.md`](CHANGELOG.md)
