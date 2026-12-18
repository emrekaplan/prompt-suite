# Changelog

## 1.3.0

- Initial release of **PromptSuite Flightlog** (`promptsuite-flightlog`).
- Append-only segmented JSONL ledger with two-layer SHA-256 hash chain (`payload_hash` -> `event_hash` -> `chain_hash`) and rebuildable SQLite query index (`index.db`).
- Claude Code and GitHub Copilot (CLI & VS Code) hooks, incremental Claude transcript tailing, local git checkpoints, and before/after SHA-256 hashing of modified workspace files.
- On-ingest secret/PII scrubbing with pre-redaction keyed `raw_hmac`, `minimal` / `standard` / `forensic` presets, fail-open gap recording, and opt-in `fail_closed` mode.
- Configurable ring-buffer retention with `pin`/`unpin` legal-hold protection and cryptographic pruning checkpoints.
- External chain anchoring (`--file`, `--git`), optional `ssh-keygen -Y` signing/verification, selective disclosure (`disclose` / `verify-disclosure`), verifiable `.zip` evidence bundles (`full` and `proof-only`), and Markdown + offline HTML timeline reports with optional read-only Shield correlation.
