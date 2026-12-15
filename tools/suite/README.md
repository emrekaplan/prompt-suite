# PromptSuite CLI

Unified installer, lifecycle manager, health checker, and Mission Control (web and terminal UI) for all PromptSuite tools (`router`, `telemetry`, `compact`, `library`, `shield`, `estimate`). Python 3.13+, stdlib-only, runs on Linux, macOS, and Windows without introducing dependencies between tools.

## Usage

### Basics

```sh
python -m prompt_suite status                      # read-only status across all tools (--json)
python -m prompt_suite doctor                      # check Python, PATH, versions, and tool health (--strict)
python -m prompt_suite control                     # Mission Control web UI on 127.0.0.1 (--open, --tui, --read-only, --writable)
python -m prompt_suite control --tui               # terminal UI (also: --open, --port, --read-only, --writable)
python -m prompt_suite control --snapshot out.html # static read-only HTML snapshot
python -m prompt_suite control --json              # status JSON for scripts
prompt-suite -V                          # print the suite version
python -m prompt_suite --info                      # show versions, data dir, and detected local source
```

Mission Control's web UI starts read-only. Enter the one-time 8-digit code printed in the terminal to unlock actions, or pass `--writable` on a trusted machine. Details are in [docs/commands.md](docs/commands.md#control).

### On / Off

Hooks and recording remain **off** after `init --apply` until enabled.

```sh
python -m prompt_suite on                          # enable telemetry recording, compact PreToolUse, shield, and estimate hooks
python -m prompt_suite on --guard --max-tokens 2000  # also enable compact oversized-paste guardrail
python -m prompt_suite off                         # disable recording, compaction, shield, and estimate hooks (--guard for guardrail)
```

### Configuration

All subcommands accept tool filters and output flags:

- `--only <mods>` / `--skip <mods>`: target specific tools (`router`, `telemetry`, `compact`, `library`, `shield`, `estimate`).
- `--claude` / `--copilot`: limit `init` or `uninstall` to one host; `--target user|project` and `--prune` control `library` sync.
- `--installer auto|uv|pip`, `--dry-run`, and `--json` for scripting.
- Suite data & staged router bundles live in `~/.local/share/prompt-suite` (`%LOCALAPPDATA%\prompt-suite` on Windows).

## Install, update, and uninstall

No tool creates a console-script `.exe`. Every command is `python -m prompt_<tool>`, and hooks store the absolute interpreter path. All tools install into one Python (the one that runs the installer), so hooks keep working inside the Copilot CLI sandbox and on IT-managed Windows clients.

### Install (recommended: the installer script)

```sh
python scripts/install.py            # asks install / uninstall / quit, then yes/no; installs each tool one by one
python scripts/install.py --yes      # no questions: install all six tools and register hooks
python scripts/install.py --yes --hosts claude      # hooks for Claude Code only (or copilot, both, none)
```

`--repair` fixes missing or modified code and rewrites hooks and skills; `uninstall --purge` also deletes data and `.bak` backups. `--enable-all` / `--disable-all` turn every installed tool on or off after install or upgrade (`prompt_suite on|off`); without either flag the installer asks "Turn all tools on now?" (default no). It asks about Claude Code and Copilot CLI separately, so you can use just one. `--hosts` skips the questions. Upgrade defaults to the hosts that already have hooks. `uninstall --hosts copilot` removes only Copilot hooks and keeps the packages while Claude hooks remain; `--keep-packages` removes hooks only. The matching suite commands are `prompt_suite init --apply --claude|--copilot` and `prompt_suite uninstall --claude|--copilot`.

It uses `uv pip install --python <this python>` when `uv` is on `PATH`, otherwise `python -m pip install`. It never needs `uv`, `pipx` or `sha256sum`. Wrappers: `scripts/install.sh`, `scripts/install.ps1`, `scripts/install.cmd`. A release bundle has `install.py` next to the wheels.

### Install (by hand)

```sh
python -m pip install ./prompt_suite-<version>-py3-none-any.whl
python -m prompt_suite install --installer pip                        # auto-detect local bundle/repo, or use --from PATH / --github
python -m prompt_suite init --apply                                   # write hooks, the /promptsuite skill & sync library templates
python -m prompt_suite on && python -m prompt_suite doctor
```

`install` installs the Python tools into the running interpreter, stages Prompt Router bundles locally, installs the Copilot CLI router if `copilot` is on `PATH`, and prints the exact Claude Code `/plugin` or `--plugin-dir` command. `init --apply` also writes the `/promptsuite` skill for both hosts (see [`/promptsuite`](docs/commands.md#promptsuite-slash-command); it runs read-only commands and prints settings-changing ones for you to run with `!`).

- Unzip the release first (the zip holds the wheels; `pip install <zip>` does not work). Verify it with `python scripts/install.py --verify prompt-suite-<version>.zip` (hashlib; no `sha256sum`). See [Verify checksums](../../README.md#verify-the-download).
- Wheels need no build step and no network. Installing from a source folder (`tools/<name>`) makes pip fetch `setuptools` once.
- Windows: use `py -3.13 -m pip ...` if `python` is not on `PATH`.
- macOS/Linux distro Pythons may refuse `pip install --user` ("externally-managed-environment", PEP 668). Create a virtualenv (`python -m venv .venv`), activate it, and run the installer again.
- There are no commands on `PATH` to fix: nothing named `prompt-*` is installed. Use `python -m prompt_suite ...`.

### Update

```sh
python -m pip install --force-reinstall ./prompt_suite-<version>-py3-none-any.whl
python -m prompt_suite upgrade --github --apply    # or --from ./prompt-suite-<version> --apply
```

`--apply` refreshes hooks and library sync files after force-reinstalling sibling tools.

### Uninstall

```sh
python scripts/install.py --uninstall              # one by one: each tool's hooks, then its package
python -m prompt_suite uninstall                   # removes hooks, /promptsuite, synced files, staged router, then sibling packages
python -m prompt_suite uninstall --purge           # also deletes local data (asks for DELETE; --yes skips)
python -m pip uninstall prompt-suite
```

Pass `--keep-packages` to remove hooks and synced files without uninstalling Python packages.

## Docs

[Command reference](docs/commands.md) · [`CHANGELOG.md`](CHANGELOG.md)
