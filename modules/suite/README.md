# Prompt Suite CLI

Unified installer, lifecycle manager, and health checker for all Prompt Suite modules (`router`, `telemetry`, `compact`, `library`, `shield`).

- **Zero external dependencies, zero hidden side effects:** Python 3.13+ standard library only, cross-platform (Linux, macOS, Windows).
- **Module independence preserved:** `prompt-suite` orchestrates installed sibling CLIs (`prompt-telemetry`, `prompt-compact`, `prompt-library`, `prompt-shield`) via subprocesses and inspects local stores read-only without introducing Python package dependencies between modules.
- **Safe defaults:** `init` is dry-run unless `--apply` is passed; `telemetry` recording, `compact` `PreToolUse` compaction, and `shield` hooks remain off until `prompt-suite on`; `uninstall` removes hooks, synced host files, and staged router bundles before removing packages, and keeps local data unless `--purge` is confirmed with `DELETE` (or `--yes`).

## Install

```sh
uv tool install ./prompt_suite-<suite-version>-py3-none-any.whl
# or from source:
uv tool install ./modules/suite
# pip works too: pip install ./modules/suite
```

## Quick start

```sh
# Install all sibling modules from an extracted release bundle, repo checkout, or GitHub Releases
prompt-suite install                          # auto-detect local bundle or repo clone
prompt-suite install --from ./prompt-suite-<version>
prompt-suite install --github                 # download + verify SHA256SUMS from GitHub Releases

# Inspect, initialize hooks & host sync, enable, check health, and generate dashboard
prompt-suite status                           # unified status table (--json supported)
prompt-suite init                             # dry-run preview
prompt-suite init --apply                     # initialize telemetry/compact hooks + sync library
prompt-suite on                               # turn on telemetry recording + compact PreToolUse
prompt-suite on --guard --max-tokens 2000     # also enable compact paste guardrail
prompt-suite doctor                           # run health and version alignment checks
prompt-suite dashboard                        # write self-contained static HTML dashboard (0600)
prompt-suite dashboard --serve                # optional read-only live view on 127.0.0.1
```

## Commands

| Command | Purpose |
|---|---|
| `install` | Install Python modules (`uv` or `pip`) and stage Prompt Router bundles |
| `upgrade` | Force-reinstall modules (`--apply` refreshes hooks and library sync) |
| `init` | Dry-run or `--apply` hook initialization (`telemetry`, `compact`) and host sync (`library`) |
| `status` | Read-only status matrix across all modules (`--json`) |
| `doctor` | Environment, version alignment, and per-module health checks (`--strict`, `--json`) |
| `on` / `off` | Toggle telemetry recording and compact `PreToolUse` (plus `--guard`) |
| `dashboard` | Unified single-page scrollable HTML report (static `0600` by default, or read-only `--serve` on `127.0.0.1`) |
| `uninstall` | Remove hooks, synced files, and staged router first, then packages (`--purge` deletes data) |

Every subcommand accepts `--only` and `--skip` (comma-separated or repeated) to target specific modules, plus `--json` for machine-readable output. See [commands reference](docs/commands.md) for all flags and details.
