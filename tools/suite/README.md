# PromptSuite CLI

Unified installer, lifecycle manager, health checker, and Mission Control (web and terminal UI) for all PromptSuite tools (`telemetry`, `compact`, `library`, `shield`, `estimate`, `flightlog`). Python 3.10+, stdlib-only, runs on Linux, macOS, and Windows without introducing dependencies between tools.

## Usage

### Basics

```sh
python -m promptsuite status                      # read-only status across all tools (--json)
python -m promptsuite doctor                      # check Python, PATH, versions, tool health and VS Code setup (--strict)
python -m promptsuite control                     # Mission Control web UI on 127.0.0.1 (--open, --tui, --read-only, --writable)
python -m promptsuite control --tui               # terminal UI (also: --open, --port, --read-only, --writable)
python -m promptsuite control --snapshot out.html # static read-only HTML snapshot
python -m promptsuite control --json              # status JSON for scripts
python -m promptsuite -V                          # print the suite version
python -m promptsuite --info                      # show versions, data dir, and detected local source
```

Mission Control's web UI starts read-only. Enter the one-time 8-digit code printed in the terminal to unlock actions. `--writable` does not skip the code; it only changes the startup banner for that run. The server always listens on 127.0.0.1. Details are in [docs/commands.md](docs/commands.md#control).

### On / Off

Hooks and recording remain **off** after `init --apply` until enabled.

```sh
python -m promptsuite on                          # enable telemetry recording, compact PreToolUse, shield, estimate, and flightlog hooks
python -m promptsuite on --guard --max-tokens 2000  # also enable compact oversized-paste guardrail
python -m promptsuite off                         # disable recording, compaction, shield, estimate, and flightlog hooks (--guard for guardrail)
```

### Configuration

`install`, `upgrade`, `init`, `status`, `doctor`, `on`, `off` and `uninstall` accept tool filters and output flags. `run`, `control` and the `--info` and `--version` top-level flags do not:

- `--only <mods>` / `--skip <mods>`: target specific tools (`telemetry`, `compact`, `library`, `shield`, `estimate`, `flightlog`).
- `--claude` / `--copilot`: limit `init` or `uninstall` to one host; `--target user|project` and `--prune` control `library` sync.
- `--installer auto|uv|pip`, `--dry-run`, and `--json` for scripting.
- Suite data lives in `~/.local/share/promptsuite` (`%LOCALAPPDATA%\promptsuite` on Windows).

## Install, update, and uninstall

No tool creates a console-script `.exe`. Every command is `python -m promptsuite_<tool>`, and hooks store the absolute interpreter path. All tools install into one Python (the one that runs the installer), so hooks keep working inside the Copilot CLI sandbox and on IT-managed Windows clients.

### Install (recommended: the installer script)

```sh
python scripts/install.py            # asks install / uninstall / quit, then yes/no; installs each tool one by one
python scripts/install.py --yes      # no questions: install all six tools and register hooks
python scripts/install.py --yes --hosts claude      # hooks for Claude Code only (or copilot, both, none)
```

`--repair` fixes missing or modified code and rewrites hooks and skills; `uninstall --purge` also deletes data and `.bak` backups. `--enable-all` / `--disable-all` turn every installed tool on or off after install or upgrade (`promptsuite on|off`); without either flag the installer asks "Turn all tools on now?" (default no). It asks about Claude Code and Copilot CLI separately, so you can use just one. `--hosts` skips the questions. Upgrade defaults to the hosts that already have hooks. `uninstall --hosts copilot` removes only Copilot hooks and keeps the packages while Claude hooks remain; `--keep-packages` removes hooks only. The matching suite commands are `promptsuite init --apply --claude|--copilot` and `promptsuite uninstall --claude|--copilot`.

It uses `uv pip install --python <this python>` when `uv` is on `PATH`, otherwise `python -m pip install`. It never needs `uv`, `pipx` or `sha256sum`. Wrappers: `scripts/install.sh`, `scripts/install.ps1`, `scripts/install.cmd`. A release bundle has `install.py` next to the wheels.

### Install (by hand)

```sh
python -m pip install ./promptsuite-<version>-py3-none-any.whl
python -m promptsuite install --installer pip                        # auto-detect local bundle/repo, or use --from PATH / --github
python -m promptsuite init --apply                                   # write hooks, the /promptsuite skill & sync library templates
python -m promptsuite on && python -m promptsuite doctor
```

`install` installs the Python tools into the running interpreter, and nothing else. `init --apply` also writes the `/promptsuite` skill for both hosts (see [`/promptsuite`](docs/commands.md#promptsuite-slash-command); it runs read-only commands and prints settings-changing ones for you to run with `!`).

- Unzip the release first (the zip holds the wheels; `pip install <zip>` does not work). Verify it with `python scripts/install.py --verify promptsuite-<version>.zip` (hashlib; no `sha256sum`). See [Verify checksums](../../README.md#verify-the-download).
- Wheels need no build step and no network. Installing from a source folder (`tools/<name>`) makes pip fetch `setuptools` once.
- Windows: use `py -3 -m pip ...` if `python` is not on `PATH`.
- macOS/Linux distro Pythons may refuse `pip install --user` ("externally-managed-environment", PEP 668). Create a virtualenv (`python -m venv .venv`), activate it, and run the installer again.
- There are no commands on `PATH` to fix: nothing named `promptsuite-*` is installed. Use `python -m promptsuite ...`.

### Update

```sh
python -m pip install --force-reinstall ./promptsuite-<version>-py3-none-any.whl
python -m promptsuite upgrade --github --apply    # or --from ./promptsuite-<version> --apply
```

`--apply` refreshes hooks and library sync files after force-reinstalling sibling tools.

### Uninstall

```sh
python scripts/install.py --uninstall              # one by one: each tool's hooks, then its package
python -m promptsuite uninstall                   # removes hooks, /promptsuite, synced files, the legacy router stage dir, then sibling packages
python -m promptsuite uninstall --purge           # also deletes local data (asks for DELETE; --yes skips)
python -m pip uninstall promptsuite
```

Pass `--keep-packages` to remove hooks and synced files without uninstalling Python packages.

## VS Code

- The Claude Code VS Code extension shares `~/.claude/settings.json` with the CLI, so the installed hooks and `/promptsuite` apply there too.
- Copilot Chat in VS Code reads hooks from `~/.copilot/hooks/`, the same files the installer writes for Copilot CLI. VS Code calls agent hooks a preview feature.
- `python -m promptsuite doctor` has a read-only VS Code section. It shows where VS Code's `settings.json` is, the `chat.useHooks`, `chat.hooks.showWarnings` and Copilot OTel values, and the Copilot hook files it found. It prints snippets to add by hand and never edits VS Code settings.
- Not yet verified in a running VS Code. See [the command reference](docs/commands.md#vs-code-doctor-check) for the settings paths on each OS.
- `python -m promptsuite doctor` warns when Claude Code is set to `bypassPermissions` or a shell profile starts an agent with permission prompts skipped. It shows the Shield `skip_permissions` mode (`block` by default). Warnings only.

## Docs

[Command reference](docs/commands.md) · [`CHANGELOG.md`](CHANGELOG.md)
