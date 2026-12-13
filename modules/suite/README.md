# PromptSuite CLI

Unified installer, lifecycle manager, health checker, and single-page dashboard for all PromptSuite modules (`router`, `telemetry`, `compact`, `library`, `shield`). Python 3.13+, stdlib-only, runs on Linux, macOS, and Windows without introducing dependencies between modules.

## Usage

### Basics

```sh
prompt-suite status                      # read-only status across all modules (--json)
prompt-suite doctor                      # check Python, PATH, versions, and module health (--strict)
prompt-suite dashboard                   # write static 0600 HTML dashboard (--open)
prompt-suite dashboard --serve           # optional read-only live view on 127.0.0.1
prompt-suite --info                      # show versions, data dir, and detected local source
```

### On / Off

Hooks and recording remain **off** after `init --apply` until enabled.

```sh
prompt-suite on                          # enable telemetry recording, compact PreToolUse, and shield hooks
prompt-suite on --guard --max-tokens 2000  # also enable compact oversized-paste guardrail
prompt-suite off                         # disable recording, compaction, and shield hooks (--guard for guardrail)
```

### Configuration

All subcommands accept module filters and output flags:

- `--only <mods>` / `--skip <mods>`: target specific modules (`router`, `telemetry`, `compact`, `library`, `shield`).
- `--claude` / `--copilot`: limit `init` or `uninstall` to one host; `--target user|project` and `--prune` control `library` sync.
- `--installer auto|uv|pip`, `--dry-run`, and `--json` for scripting.
- Suite data & staged router bundles live in `~/.local/share/prompt-suite` (`%LOCALAPPDATA%\prompt-suite` on Windows).

## Install, update, and uninstall

### Install

```sh
uv tool install ./prompt_suite-<version>-py3-none-any.whl   # or: uv tool install ./modules/suite (pip also works)
prompt-suite install                                        # auto-detect local bundle/repo, or use --from PATH / --github
prompt-suite init --apply                                   # write hooks (telemetry, compact, shield) & sync library templates
prompt-suite on && prompt-suite doctor
```

`install` stages Prompt Router bundles locally, installs Copilot CLI router if `copilot` is on `PATH`, and prints the exact Claude Code `/plugin` or `--plugin-dir` command.

### Update

```sh
uv tool install --force ./prompt_suite-<version>-py3-none-any.whl
prompt-suite upgrade --github --apply    # or --from ./prompt-suite-<version> --apply
```

`--apply` refreshes hooks and library sync files after force-reinstalling sibling modules.

### Uninstall

```sh
prompt-suite uninstall                   # removes hooks, synced files, staged router, then sibling packages
prompt-suite uninstall --purge           # also deletes local data (asks for DELETE; --yes skips)
uv tool uninstall prompt-suite           # or: pip uninstall prompt-suite
```

Pass `--keep-packages` to remove hooks and synced files without uninstalling Python packages.

## Docs

[Command reference](docs/commands.md) · [`CHANGELOG.md`](CHANGELOG.md)
