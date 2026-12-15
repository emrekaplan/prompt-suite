# Changelog — Prompt Library

All notable changes to `modules/library/` are documented here under the unified PromptSuite version.

## [Unreleased]

### Fixed

- Hints ("Next: ...", "Enable with: ...") print the absolute interpreter that is running instead of a bare `python`, which can be a different install.

### Changed

- Windows clipboard no longer calls PowerShell: writes use `%SystemRoot%\System32\clip.exe` by absolute path. macOS and Linux are unchanged.
- **BREAKING:** removed the `prompt-library` console script (no `.exe` launcher). Use `python -m prompt_library`.
- No console script: run `python -m prompt_library`.

- Added `-V` as a short form of `--version` and `doctor --json` (CLI alignment across tools).

- Added `prompt-library status [--json]` (same data as `--info`) for scripts and the suite.

## [1.7.0] - 2026-12-09

- Initial release of **Prompt Library** (`modules/library/`, CLI `prompt-library`).
- Plain-file Markdown template library (Python 3.13+, stdlib-only, no SQLite DB) with layered precedence: project (`.prompt-library/`) > user (`~/.local/share/prompt-library/templates/`) > built-in pack.
- Ships 8 curated starter templates (`code-review`, `bug-triage`, `test-writer`, `refactor-plan`, `pr-summary`, `explain-code`, `security-audit`, `commit-msg`).
- Declarative renderer supporting `{{var}}`, `{{var|default}}`, `{{#if var}}...{{/if}}`, CLI `--var`, `--var-file`, piped stdin binding, and `--clip` clipboard copy.
- Safe native sync/unsync (`prompt-library sync --apply`) to Claude Code skills (`SKILL.md`) and GitHub Copilot prompt files (`.prompt.md`) with default `pl-` prefix, managed markers, collision protection, and `--prune`.
- Authoring (`new`, `fork`, `delete`), CI-friendly `lint` (syntax, frontmatter, undeclared/unused vars, token budgets), and offline `.tar.gz`/folder `export` and `import`.
