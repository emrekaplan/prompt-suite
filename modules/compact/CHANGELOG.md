# Changelog — Prompt Compact

All notable changes to `modules/compact/` are documented here under the unified Prompt Suite version.

## [1.6.0] - 2026-12-09

- Initial release of **Prompt Compact** (`modules/compact/`, CLI `prompt-compact`).
- Deterministic, stdlib-only local compaction engine (Python 3.13+, zero external dependencies).
- Tool & command output compaction via conservative `PreToolUse` hooks (Claude Code & Copilot CLI) and `prompt-compact run -- <cmd>` with core coding filters: Git (`status`, `diff`, `log`), Tests (`pytest`, `unittest`, `jest`/`vitest`/`npm`/`pnpm`/`yarn test`, `go test`, `cargo test`), Search/Listing (`rg`, `grep`, `ls`, `find`), Linters/Builds (`ruff`, `mypy`, `eslint`, `tsc`, `cargo`/`npm`/`pnpm`/`yarn build`), plus generic fallback.
- Failure-only raw-output ring buffer (`0600`, last 20 failures) via `prompt-compact raw`.
- User prompt & pasted-blob compaction (`prompt-compact text`, `prompt-compact clip`) with `safe`, `balanced`, and `aggressive` presets and strict protection for code blocks, inline code, URLs, paths, flags, and quoted strings.
- Opt-in `UserPromptSubmit` oversized-paste guardrail (`prompt-compact guard on`) with one-shot retry bypass.
- Standalone local SQLite savings store (`prompt-compact stats`, `prompt-compact tail`) and user-owned `config.json` with per-repo overrides.
