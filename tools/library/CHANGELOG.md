# Changelog — Prompt Library

All notable changes to `modules/library/` are documented here under the unified PromptSuite version.

## [Unreleased]

- `prompt-library doctor --json` prints a machine-readable report (`ok`, `issues`, counts).

## [1.7.0] - 2026-12-09

- Initial release of **Prompt Library** (`modules/library/`, CLI `prompt-library`).
- Plain-file Markdown template library (Python 3.13+, stdlib-only, no SQLite DB) with layered precedence: project (`.prompt-library/`) > user (`~/.local/share/prompt-library/templates/`) > built-in pack.
- Ships 8 curated starter templates (`code-review`, `bug-triage`, `test-writer`, `refactor-plan`, `pr-summary`, `explain-code`, `security-audit`, `commit-msg`).
- Declarative renderer supporting `{{var}}`, `{{var|default}}`, `{{#if var}}...{{/if}}`, CLI `--var`, `--var-file`, piped stdin binding, and `--clip` clipboard copy.
- Safe native sync/unsync (`prompt-library sync --apply`) to Claude Code skills (`SKILL.md`) and GitHub Copilot prompt files (`.prompt.md`) with default `pl-` prefix, managed markers, collision protection, and `--prune`.
- Authoring (`new`, `fork`, `delete`), CI-friendly `lint` (syntax, frontmatter, undeclared/unused vars, token budgets), and offline `.tar.gz`/folder `export` and `import`.
