# Prompt Suite CLI Command Reference

All subcommands accept `--only <mods>`, `--skip <mods>`, and `--json`. Valid module names are `router`, `telemetry`, `compact`, and `library`.

## Top-level flags

- `prompt-suite --version` / `-V`: Print installed `prompt-suite` version.
- `prompt-suite --info [--json]`: Show Python version, suite data directory, auto-detected local source, and installed module versions.

## `install` & `upgrade`

```sh
prompt-suite install [--from PATH_OR_URL] [--github [VERSION]] [--repo OWNER/REPO] \
  [--installer auto|uv|pip] [--force] [--dry-run] [--only MODS] [--skip MODS] [--json]

prompt-suite upgrade [--from PATH_OR_URL] [--github [VERSION]] [--repo OWNER/REPO] \
  [--installer auto|uv|pip] [--apply] [--dry-run] [--only MODS] [--skip MODS] [--json]
```

- **Source precedence:** explicit `--from` > explicit `--github` > auto-detected local bundle or repo clone from the current working directory.
- **Archive & download security:** Remote `--from` URLs and `--github` downloads accept `https://` only; `--github` verifies `SHA256SUMS` using constant-time SHA-256 comparison; `.zip` and `.tar.gz` extraction rejects path traversal (`..`), absolute paths, and symlinks.
- **Router handling:** Stages Claude and Copilot plugin directories under `~/.local/share/prompt-suite/router/` (`%LOCALAPPDATA%\prompt-suite\router` on Windows). Never edits Claude Code's internal plugin registry; invokes `copilot plugin install` / `update` if `copilot` CLI is on `PATH` and prints exact Claude `/plugin` and `--plugin-dir` commands.

## `init`

```sh
prompt-suite init [--apply] [--claude] [--copilot] [--target user|project] [--prune] \
  [--only MODS] [--skip MODS] [--json]
```

- Dry-run by default. With `--apply`, runs `prompt-telemetry init --apply`, `prompt-compact init --apply`, and `prompt-library sync --apply`.
- Telemetry recording and Compact `PreToolUse` compaction stay **off** after `init --apply`.

## `on` & `off`

```sh
prompt-suite on [--guard] [--max-tokens N] [--only MODS] [--skip MODS] [--json]
prompt-suite off [--guard] [--only MODS] [--skip MODS] [--json]
```

- Toggles `prompt-telemetry` recording and `prompt-compact` `PreToolUse` rewriting.
- Pass `--guard` (and optional `--max-tokens` on `on`) to toggle Compact's `UserPromptSubmit` oversized-paste guardrail simultaneously.

## `status` & `doctor`

```sh
prompt-suite status [--only MODS] [--skip MODS] [--json]
prompt-suite doctor [--strict] [--only MODS] [--skip MODS] [--json]
```

- `status` is strictly read-only and reports installed state, versions, hook coverage, synced template counts, and detected/staged router status.
- `doctor` checks Python 3.13+, `uv`/`claude`/`copilot` availability, config parse health, version alignment against `prompt-suite`, and runs each installed module's `doctor` command. Pass `--strict` to exit `1` if any selected module is missing.

## `uninstall`

```sh
prompt-suite uninstall [--claude] [--copilot] [--purge] [--yes] [--keep-packages] \
  [--installer auto|uv|pip] [--only MODS] [--skip MODS] [--json]
```

- **Two-stage removal:** First runs each selected module's `uninstall` to remove Claude/Copilot hooks and managed library sync files, plus removes staged router bundles (and runs `copilot plugin uninstall prompt-router` if installed). Then uninstalls sibling Python packages unless `--keep-packages` is set.
- Local SQLite databases, templates, and configs are preserved unless `--purge` is passed and confirmed by typing `DELETE` (or `--yes` in scripts).
