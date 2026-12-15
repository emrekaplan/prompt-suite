# PromptSuite CLI Command Reference

All subcommands accept `--only <mods>`, `--skip <mods>`, and `--json`. Valid tool names are `router`, `telemetry`, `compact`, `library`, `shield`, and `estimate`.

## Top-level flags

- `python -m prompt_suite --version` / `-V`: Print installed `prompt-suite` version.
- `python -m prompt_suite --info [--json]`: Show Python version, suite data directory, auto-detected local source, and installed tool versions.

## `install` & `upgrade`

```sh
python -m prompt_suite install [--from PATH_OR_URL] [--github [VERSION]] [--repo OWNER/REPO] \
  [--installer auto|uv|pip] [--force] [--dry-run] [--only MODS] [--skip MODS] [--json]

python -m prompt_suite upgrade [--from PATH_OR_URL] [--github [VERSION]] [--repo OWNER/REPO] \
  [--installer auto|uv|pip] [--apply] [--dry-run] [--only MODS] [--skip MODS] [--json]
```

- **Where tools go:** into the interpreter running the suite (`uv pip install --python <it>` or `python -m pip install`, with `--user` outside a venv). Never `uv tool` or `pipx`: those add per-tool venvs and console-script `.exe` launchers. A standalone script does the same one tool at a time: `python scripts/install.py` (see the [root README](../../../README.md#install)).
- **Source precedence:** explicit `--from` > explicit `--github` > auto-detected local bundle or repo clone from the current working directory.
- **Archive & download security:** Remote `--from` URLs and `--github` downloads accept `https://` only; `--github` verifies `SHA256SUMS` using constant-time SHA-256 comparison; `.zip` and `.tar.gz` extraction rejects path traversal (`..`), absolute paths, and symlinks.
- **Router handling:** Stages Claude and Copilot plugin directories under `~/.local/share/prompt-suite/router/` (`%LOCALAPPDATA%\prompt-suite\router` on Windows). Never edits Claude Code's internal plugin registry; invokes `copilot plugin install` / `update` if `copilot` CLI is on `PATH` and prints exact Claude `/plugin` and `--plugin-dir` commands.

## `init`

```sh
python -m prompt_suite init [--apply] [--claude] [--copilot] [--target user|project] [--prune] \
  [--only MODS] [--skip MODS] [--json]
```

- Dry-run by default. With `--apply`, runs `python -m prompt_telemetry init --apply`, `python -m prompt_compact init --apply`, `python -m prompt_shield init --apply`, `python -m prompt_estimate init --apply`, and `python -m prompt_library sync --apply`.
- Also writes the `/promptsuite` skill to `~/.claude/skills/promptsuite/SKILL.md` and `~/.copilot/skills/promptsuite/SKILL.md` (only for the hosts selected by `--claude`/`--copilot`; both when neither is given). `uninstall` removes it again; a file without the "managed by prompt-suite" marker is left alone.
- Hooks are written as `<absolute python> -m prompt_<tool> hook <client>`. Older entries that name a console script (`prompt-shield`, ...) are rewritten in place on the next `init --apply`.
- Telemetry recording, Compact `PreToolUse` compaction, Shield hooks, and Estimate hooks stay **off** after `init --apply`.

## `run` and the `/promptsuite` slash command

```sh
python -m prompt_suite run <tool> [args...]     # tool: shield, compact, estimate, telemetry, library, suite
python -m prompt_suite run list                 # tools and examples
```

`run` executes `<python> -m prompt_<tool> <args>` and passes through the exit code. It is what the `/promptsuite` skill calls, so no exe is involved and the interpreter path is absolute (it resolves inside the Copilot CLI sandbox).

<a id="promptsuite-slash-command"></a>

In Claude Code and Copilot CLI chat:

| Chat | Runs |
| --- | --- |
| `/promptsuite shield on` | `python -m prompt_suite run shield on` |
| `/promptsuite compact ste on` | `python -m prompt_suite run compact ste on` |
| `/promptsuite estimate doctor` | `python -m prompt_suite run estimate doctor` |
| `/promptsuite router ste on` | no command: follows the router plugin's `ste` skill (`eco`, `balanced`, `smart`, `off`, `ste`, `strategy` map the same way) |
| `/promptsuite` | `run list` |

- Not available through `/promptsuite`: `suite install`, `upgrade`, `uninstall`, `control` (run them in a terminal). Arguments with shell characters are refused by the skill.
- The skill is user-level and `disable-model-invocation`: only you can start it. Claude Code gets an `allowed-tools` rule for exactly `<python> -m prompt_suite run`, so it runs without a prompt (not written when the Python path contains spaces).
- **Toggles run in your terminal.** `run` executes read-only commands (`status`, `doctor`, `stats`, `tail`, `config show`, `list`, ...). Anything that changes settings (`on`, `off`, `config ...`, `prune`, `ste on`, ...) is not run: it prints the exact command and exits with code 3. In Claude Code type `!` and paste it (it runs as you, outside the sandbox); in Copilot CLI use a terminal. Reason: Claude Code's sandbox blocks writes to `~/.local/share/prompt-*` (`Operation not permitted`), and auto mode refuses an agent switching guardrail tools on or off. Unknown commands count as changes.
- Router has no command line; STE on router is a per-session chat setting, so the skill forwards to the router skill.

## `on` & `off`

```sh
python -m prompt_suite on [--guard] [--max-tokens N] [--only MODS] [--skip MODS] [--json]
python -m prompt_suite off [--guard] [--only MODS] [--skip MODS] [--json]
```

- Toggles `prompt-telemetry` recording, `prompt-compact` `PreToolUse` rewriting, and `prompt-shield` prompt/tool-call guarding, plus `prompt-estimate` advisory hooks.
- Pass `--guard` (and optional `--max-tokens` on `on`) to toggle Compact's `UserPromptSubmit` oversized-paste guardrail simultaneously.

## `status` & `doctor`

```sh
python -m prompt_suite status [--only MODS] [--skip MODS] [--json]
python -m prompt_suite doctor [--strict] [--only MODS] [--skip MODS] [--json]
```

- `status` is strictly read-only and reports installed state, versions, hook coverage, synced template counts, shield event counts, and detected/staged router status.
- `doctor` checks Python 3.13+, `uv`/`claude`/`copilot` availability, config parse health, version alignment against `prompt-suite`, and runs each installed tool's `doctor` command. Pass `--strict` to exit `1` if any selected tool is missing.

## `uninstall`

```sh
python -m prompt_suite uninstall [--claude] [--copilot] [--purge] [--yes] [--keep-packages] \
  [--installer auto|uv|pip] [--only MODS] [--skip MODS] [--json]
```

- **Two-stage removal:** First runs each selected tool's `uninstall` to remove Claude/Copilot hooks and managed library sync files, plus removes staged router bundles (and runs `copilot plugin uninstall prompt-router` if installed). Then uninstalls sibling Python packages unless `--keep-packages` is set.
- Local SQLite databases, JSONL event logs, templates, and configs are preserved unless `--purge` is passed and confirmed by typing `DELETE` (or `--yes` in scripts).

## `control`

```sh
python -m prompt_suite control [--days 7] [--open] [--tui] [--port 0] [--read-only | --writable] [--json] [--snapshot PATH]
```

`--snapshot PATH` writes a static, read-only HTML page. `--json` prints the same status data as JSON. `--tui` opens the terminal UI.

- **Web UI (default):** serves on `127.0.0.1` only (`--port 0` picks a free port). Shows tool health cards, KPIs, the daily used/saved chart, per-tool summaries, **in-flight turns** (telemetry `open`, estimate `pending`), a unified recent-activity feed, and live job logs over Server-Sent Events (polling fallback). Numbers and ids only: no prompt text, commands, paths or secrets.
- **Lifecycle:** install, upgrade, init, on/off and uninstall with a source picker (auto, GitHub release, path or URL), tool filter, and a dry-run preview for install, upgrade and init. Uninstall asks for confirmation in a modal; `--purge` needs a typed `DELETE`. Manual steps (the Claude Code router plugin, removing the suite itself) are shown as commands.
- **Configure:** forms for compact (preset, guard, guard tokens, STE), telemetry budgets, shield (preset, tool action, fail-closed, surfaces), estimate (preset, advisory, thresholds) and library (prefix, built-ins, sync). Every field is validated in the suite and then applied through the owning tool's own CLI.
- **Jobs:** one job at a time, cancellable, with a 500-line in-memory log. Jobs run as subprocesses of `prompt-suite`, so they take the same `ops.lock` as the CLI.
- **Security model:** the web UI starts read-only. A single-use 8-digit code printed in the terminal (5 wrong attempts burn it) or `--writable` yields an `HttpOnly; SameSite=Strict` session cookie. Every write also requires a matching `Host`, `Origin`, `Sec-Fetch-Site`, `Content-Type: application/json` and `X-CSRF-Token`. `--read-only` never issues a session and answers `405` to every write. CSP is nonce-only (`default-src 'none'`, no `unsafe-inline`). `--writable` skips the code, so any local page that can reach the URL can act: use it only on a trusted machine.
- **Terminal UI (`--tui`):** stdlib only; uses `curses` when available and a line-based screen otherwise (for example on Windows). Always writable. Keys: `1`-`5` or `Tab` switch screens (Status, Activity, Actions, Config, Job), `j`/`k` or arrows move, `Enter` runs or changes the selected item, `p` previews (dry run), `c` cancels the running job, `r` refreshes, `?` help, `q` quit. In the line-based fallback type a key (`up`, `down`, `tab`, `esc`, or an empty line for Enter) and press Enter.

## Conventions shared by every tool CLI

| Topic | Rule |
|---|---|
| Version | `-V`, `--version` on every CLI |
| Machine output | `--json` for one structured format. `status --json` and `doctor --json` exist on every tool. `--format` is used only where there are several formats (telemetry `export`, `sql`, `summary`, `pr-summary`; shield `scan` also has `--sarif`) |
| Tool toggle | `on` / `off`. Rules and commands use `config enable` / `config disable`. Settings take `on` / `off` |
| Targets | `--claude` / `--copilot` select hosts (both if neither). `--host` picks one host for a single calculation |
| Preview model | Config writers (`init`, `sync`) preview first and need `--apply`. Installers (`install`, `upgrade`) run unless `--dry-run`. Telemetry `prune` is a dry run unless `--yes` |
| Retention | `prune --older-than DAYS [--dry-run]` (telemetry, shield, estimate). `--dry-run` previews and changes nothing; telemetry already defaults to a dry run unless `--yes` |
| Recent events | `tail [-n N | --limit N] [--json]` (telemetry, shield, estimate) |
| Time window | `stats --days N` (telemetry, shield, estimate) |
| Uninstall | `uninstall [--claude] [--copilot] [--purge] [--yes]` (`--purge` asks you to type DELETE unless `--yes`) |
| No subcommand | Print help, exit 0 |
