# PromptSuite CLI

Unified installer, lifecycle manager, health checker, and Mission Control (web and terminal UI) for all PromptSuite tools (`router`, `telemetry`, `compact`, `library`, `shield`, `estimate`). Python 3.13+, stdlib-only, runs on Linux, macOS, and Windows without introducing dependencies between tools.

## Usage

### Basics

```sh
prompt-suite status                      # read-only status across all tools (--json)
prompt-suite doctor                      # check Python, PATH, versions, and tool health (--strict)
prompt-suite control                     # Mission Control web UI on 127.0.0.1 (--open, --tui, --read-only, --writable)
prompt-suite control --tui               # terminal UI (also: --open, --port, --read-only, --writable)
prompt-suite control --snapshot out.html # static read-only HTML snapshot
prompt-suite control --json              # status JSON for scripts
prompt-suite -V                          # print the suite version
prompt-suite --info                      # show versions, data dir, and detected local source
```

Mission Control's web UI starts read-only. Enter the one-time 8-digit code printed in the terminal to unlock actions, or pass `--writable` on a trusted machine. Details are in [docs/commands.md](docs/commands.md#control).

### On / Off

Hooks and recording remain **off** after `init --apply` until enabled.

```sh
prompt-suite on                          # enable telemetry recording, compact PreToolUse, shield, and estimate hooks
prompt-suite on --guard --max-tokens 2000  # also enable compact oversized-paste guardrail
prompt-suite off                         # disable recording, compaction, shield, and estimate hooks (--guard for guardrail)
```

### Configuration

All subcommands accept tool filters and output flags:

- `--only <mods>` / `--skip <mods>`: target specific tools (`router`, `telemetry`, `compact`, `library`, `shield`, `estimate`).
- `--claude` / `--copilot`: limit `init` or `uninstall` to one host; `--target user|project` and `--prune` control `library` sync.
- `--installer auto|uv|pip`, `--dry-run`, and `--json` for scripting.
- Suite data & staged router bundles live in `~/.local/share/prompt-suite` (`%LOCALAPPDATA%\prompt-suite` on Windows).

## Install, update, and uninstall

### Install

```sh
uv tool install ./prompt_suite-<version>-py3-none-any.whl   # or: uv tool install ./tools/suite (pip also works)
prompt-suite install                                        # auto-detect local bundle/repo, or use --from PATH / --github
prompt-suite init --apply                                   # write hooks (telemetry, compact, shield, estimate) & sync library templates
prompt-suite on && prompt-suite doctor
```

`install` stages Prompt Router bundles locally, installs Copilot CLI router if `copilot` is on `PATH`, and prints the exact Claude Code `/plugin` or `--plugin-dir` command.

#### Without uv (pip or pipx)

`uv` is optional. Python 3.13+ with `pip` is enough. Unzip the release first (the zip holds the wheels; `pip install <zip>` does not work).

```sh
# Windows (PowerShell)
py -3.13 -m pip install --user .\prompt-suite-<version>\prompt_suite-<version>-py3-none-any.whl
prompt-suite install --from .\prompt-suite-<version> --installer pip
# macOS / Linux
python3 -m pip install --user ./prompt-suite-<version>/prompt_suite-<version>-py3-none-any.whl
prompt-suite install --from ./prompt-suite-<version> --installer pip
```

- `prompt-suite: command not found`: add pip's user Scripts folder to `PATH`, then open a new terminal. Windows: `py -3.13 -c "import site,os;print(os.path.join(os.path.dirname(site.getusersitepackages()),'Scripts'))"` (usually `%APPDATA%\Python\Python313\Scripts`). macOS/Linux: `~/.local/bin`.
- `pipx install <wheel>` also works; the suite then installs each tool with `pipx` too. Without `pipx`, `--installer pip` needs `pip` in the same Python.
- macOS/Linux distro Pythons may refuse `pip install --user` ("externally-managed-environment", PEP 668). Use `pipx`, `uv`, or a virtualenv instead.
- Verify the download first: see [Verify checksums](../../README.md#verify-the-download).

### Update

```sh
uv tool install --force ./prompt_suite-<version>-py3-none-any.whl
prompt-suite upgrade --github --apply    # or --from ./prompt-suite-<version> --apply
```

`--apply` refreshes hooks and library sync files after force-reinstalling sibling tools.

### Uninstall

```sh
prompt-suite uninstall                   # removes hooks, synced files, staged router, then sibling packages
prompt-suite uninstall --purge           # also deletes local data (asks for DELETE; --yes skips)
uv tool uninstall prompt-suite           # or: pip uninstall prompt-suite
```

Pass `--keep-packages` to remove hooks and synced files without uninstalling Python packages.

## Docs

[Command reference](docs/commands.md) · [`CHANGELOG.md`](CHANGELOG.md)
