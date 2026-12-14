# Changelog — Prompt Shield

All notable changes to `modules/shield/` (`prompt-shield`) are recorded here under PromptSuite's unified release versions.

## [Unreleased]

- `PROMPT_SHIELD` is parsed by the shared `envflag` helper (same accepted values as before).

## [1.10.0] - 2026-12-12

### Added

- Initial **Prompt Shield** module (`modules/shield/`, CLI `prompt-shield`): Python 3.13+ stdlib-only local secret/PII leak blocker and tool-call guardrail for Claude Code and GitHub Copilot CLI.
- Outbound prompt protection (`UserPromptSubmit` / `userPromptSubmitted`) with `safe`, `balanced` (default), and `strict` presets, typed deterministic per-run redaction (`[REDACTED:LABEL:N]`), `0600` redacted copy recovery (plus optional clipboard copy), hard blocks for high-confidence secrets, and 60s HMAC-tracked re-submit override for medium/PII findings.
- `PreToolUse` / `preToolUse` guarding for dangerous/exfiltration shell commands (unwrapping `prompt-compact run --`), sensitive file paths, and secret-bearing `Write`/`Edit` payloads — forcing `ask` confirmation by default with opt-in `deny` globally or per rule.
- Offline & CI CLI utilities: `prompt-shield scan` (files, recursive directories, stdin, and `--staged` git diff with text, `--json`, and `--sarif` outputs), `redact`, and `clip`.
- User-only configuration (`~/.local/share/prompt-shield/config.json`), custom regex rules, per-repo overrides/allowlists, fail-open default with opt-in `fail_closed`, and append-only `0600` `events.jsonl` metadata log with keyed HMAC-SHA256 fingerprints (`stats`, `tail`, `prune`).
