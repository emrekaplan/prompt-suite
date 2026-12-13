# PromptSuite CLI Command Reference

All subcommands accept `--only <mods>`, `--skip <mods>`, and `--json`. Valid tool names are `router`, `telemetry`, `compact`, `library`, `shield`, and `estimate`.

## Top-level flags

- `prompt-suite --version` / `-V`: Print installed `prompt-suite` version.
- `prompt-suite --info [--json]`: Show Python version, suite data directory, auto-detected local source, and installed tool versions.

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

- Dry-run by default. With `--apply`, runs `prompt-telemetry init --apply`, `prompt-compact init --apply`, `prompt-shield init --apply`, `prompt-estimate init --apply`, and `prompt-library sync --apply`.
- Telemetry recording, Compact `PreToolUse` compaction, Shield hooks, and Estimate hooks stay **off** after `init --apply`.

## `on` & `off`

```sh
prompt-suite on [--guard] [--max-tokens N] [--only MODS] [--skip MODS] [--json]
prompt-suite off [--guard] [--only MODS] [--skip MODS] [--json]
```

- Toggles `prompt-telemetry` recording, `prompt-compact` `PreToolUse` rewriting, and `prompt-shield` prompt/tool-call guarding, plus `prompt-estimate` advisory hooks.
- Pass `--guard` (and optional `--max-tokens` on `on`) to toggle Compact's `UserPromptSubmit` oversized-paste guardrail simultaneously.

## `status` & `doctor`

```sh
prompt-suite status [--only MODS] [--skip MODS] [--json]
prompt-suite doctor [--strict] [--only MODS] [--skip MODS] [--json]
```

- `status` is strictly read-only and reports installed state, versions, hook coverage, synced template counts, shield event counts, and detected/staged router status.
- `doctor` checks Python 3.13+, `uv`/`claude`/`copilot` availability, config parse health, version alignment against `prompt-suite`, and runs each installed tool's `doctor` command. Pass `--strict` to exit `1` if any selected tool is missing.

## `uninstall`

```sh
prompt-suite uninstall [--claude] [--copilot] [--purge] [--yes] [--keep-packages] \
  [--installer auto|uv|pip] [--only MODS] [--skip MODS] [--json]
```

- **Two-stage removal:** First runs each selected tool's `uninstall` to remove Claude/Copilot hooks and managed library sync files, plus removes staged router bundles (and runs `copilot plugin uninstall prompt-router` if installed). Then uninstalls sibling Python packages unless `--keep-packages` is set.
- Local SQLite databases, JSONL event logs, templates, and configs are preserved unless `--purge` is passed and confirmed by typing `DELETE` (or `--yes` in scripts).

## `dashboard`

```sh
prompt-suite dashboard [--days 7] [-o PATH] [--open] [--serve] [--port 0] [--json]
```

- **Default (static snapshot):** Writes a single self-contained HTML file (`0600` permissions) to `~/.local/share/prompt-suite/dashboard.html` (`%LOCALAPPDATA%\prompt-suite\dashboard.html` on Windows) or `-o PATH` with zero open ports and zero external network dependencies.
- **Single-page overview:** Shows 6-tool health cards (with copyable CLI setup commands), unified KPIs (tokens used, tokens saved, effective reduction %, cache hit ratio, routed share), a combined daily `Tokens used` vs `Tokens saved` SVG chart, per-tool summary cards (`Telemetry`, `Router`, `Compact`, `Library`, `Shield`, `Estimate`), and searchable, sortable breakdown tables for repositories, models, and compacted commands.
- **Live read-only server (`--serve`):** Binds strictly to `127.0.0.1` (`--port 0` picks an ephemeral port), allows `GET`/`HEAD` only (`405` on writes), enforces strict `Host` validation, `Sec-Fetch-Site` filtering on `/api/data`, and per-request CSP nonces (`default-src 'none'`).
- **Privacy:** Never exposes raw prompt text or secrets. Leaves `prompt-telemetry dashboard` unchanged.
