# Changelog — Prompt Suite CLI

All notable changes to `modules/suite/` are documented here under the unified Prompt Suite version.

## [1.8.0] - 2026-12-10

- Initial release of **Prompt Suite CLI** (`modules/suite/`, CLI `prompt-suite`).
- Stdlib-only Python 3.13+ package (`dependencies = []`) managing `router`, `telemetry`, `compact`, and `library` without coupling modules together.
- Added `install` and `upgrade` with local bundle/repo auto-detection, `--from <path-or-url>`, and `--github [version]` download with `SHA256SUMS` verification and zip-slip/symlink protection; prefers `uv tool install` with `pip` fallback.
- Stages `prompt-router` Claude and Copilot bundles locally under `~/.local/share/prompt-suite/router/`, invokes `copilot plugin` when available, and prints exact Claude Code `/plugin` and `--plugin-dir` commands without touching `~/.claude/plugins/`.
- Added `init` (dry-run by default; `--apply` initializes `telemetry` & `compact` hooks and syncs `library` templates while leaving recording/compaction off), `on`/`off` (including `--guard`), read-only `status`, `doctor` (`--strict`), and two-stage safe `uninstall` (`--keep-packages`, `--purge`, `--yes`).
- Added `--only` / `--skip` module filtering and `--json` output across all commands.
