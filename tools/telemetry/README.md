# Prompt Telemetry

Local-first per-prompt token, latency, tool-call, and tier telemetry for **Claude Code** and **GitHub Copilot**, stored in local SQLite (`0600`). Python 3.13+, stdlib-only, runs on Linux, macOS, and Windows with no server or outbound traffic.

## Usage

### Basics

```sh
python -m prompt_telemetry tail [-n 20] [--json]                 # recent prompts with tokens and latency
python -m prompt_telemetry stats --days 7 --by day              # totals (--by day|repo|model|client|tier|session|user)
python -m prompt_telemetry timeline <session_id>                # chronological prompts, model calls, and tools
python -m prompt_telemetry show <prompt_id>                     # full breakdown for one prompt
python -m prompt_telemetry routing                              # legacy: tokens per routing tier (data from the removed Prompt Router)
python -m prompt_telemetry dashboard [--days 7] [-o path]       # generate static self-contained HTML report
python -m prompt_telemetry pr-summary                           # AI usage on the current branch for PR notes
python -m prompt_telemetry doctor                               # check hooks, OTel files, permissions, and budgets
```

Records only local Claude Code and GitHub Copilot CLI sessions using local hooks (not web/cloud chats).

### On / Off

Recording is **off** by default. Prompts during off periods are skipped and never backfilled.

```sh
python -m prompt_telemetry on                      # start recording
python -m prompt_telemetry off                     # pause recording (hooks stay installed)
python -m prompt_telemetry status [--json]           # show recording state and storage backend (doctor --json for checks)
```

### Configuration

- **Data folder:** `~/.local/share/prompt-telemetry` (`%LOCALAPPDATA%\prompt-telemetry` on Windows; override with `PROMPT_TELEMETRY_HOME`).
- **Disable prompt previews:** set `PROMPT_TELEMETRY_CAPTURE=off` or `{"capture": "off"}` in `config.json` (stores keyed HMAC hash only).
- **Stop recording for one process:** set `PROMPT_TELEMETRY=0` (also `false`, `off` or `no`, case-insensitive). Hooks then record nothing in that process.
- **Budgets & auto summaries:** `python -m prompt_telemetry budget set --daily 2M --monthly 40M` (`budget clear`) and `python -m prompt_telemetry summary --auto md,json|off`.
- **Copilot tokens, status line, MCP:** Copilot token counts require `COPILOT_OTEL_FILE_EXPORTER_PATH` (or VS Code OTel settings); optional Claude Code status line and stdio MCP server (`python -m prompt_telemetry mcp`) are documented in [setup](docs/setup.md).

## Install, update, and uninstall

### Install

Easiest: `python scripts/install.py` (asks yes/no, installs every tool one by one; uv optional). No `.exe` launcher is created: hooks and commands run `python -m prompt_telemetry`, so they also work inside the Copilot CLI sandbox ([details](../shield/README.md#copilot-cli-sandbox-hook-failed-0x80070002)). By hand:

```sh
python -m pip install ./prompt_telemetry-<version>-py3-none-any.whl
python -m prompt_telemetry init --apply                                   # create DB + merge Claude Code and Copilot CLI hooks
python -m prompt_telemetry on && python -m prompt_telemetry doctor
```

Use `init --claude --apply` or `init --copilot --apply` to configure one host only.

### Update

```sh
python -m pip install --force-reinstall ./prompt_telemetry-<version>-py3-none-any.whl
python -m prompt_telemetry init --apply                                           # refresh hooks safely
```

The SQLite schema upgrades automatically on first run; `--force` ensures upgrades across suite version renumbering.

### Uninstall

Remove hooks first, then uninstall the package:

```sh
python -m prompt_telemetry uninstall               # removes Claude/Copilot hooks & status line, keeps data (--claude|--copilot)
python -m prompt_telemetry uninstall --purge       # also deletes local DB/data (asks for DELETE; --yes skips)
python -m pip uninstall prompt-telemetry
```

Manually unset `COPILOT_OTEL_FILE_EXPORTER_PATH` and remove any VS Code OTel or MCP config you added.

## Docs

[Setup](docs/setup.md) · [Commands](docs/commands.md) · [Privacy & storage](docs/privacy-storage.md) · [Schema](docs/schema.md) · [MCP](docs/mcp.md) · [Integrity](docs/integrity.md) · [Troubleshooting](docs/troubleshooting.md) · [Development](docs/development.md) · [`CHANGELOG.md`](CHANGELOG.md)
