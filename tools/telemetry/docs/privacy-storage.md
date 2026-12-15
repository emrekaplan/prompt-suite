# Privacy and storage

## Turning recording off

Recording is off until you first run `python -m promptsuite_telemetry on` (see [Set up](setup.md#1-create-the-database-and-hooks)).

```sh
python -m promptsuite_telemetry off      # pause: hooks do nothing
python -m promptsuite_telemetry status   # recording: off · storage: sqlite · summary: off
python -m promptsuite_telemetry on       # resume
```

- The off period is saved in `config.json` in the data directory. Claude transcript entries and Copilot OTel spans timestamped inside it are skipped when those files are read later, so turning back on does not import what happened while off.
- Hooks stay installed; nothing else changes. The status line shows `PT off`.

## Retention

`prune --older-than DAYS` is the only command that deletes telemetry. It does not touch the source files: `rescan --all` would import pruned prompts again from Claude transcripts and Copilot exports that are still on disk.

## Storage and privacy details

- Data dir: `$PROMPTSUITE_TELEMETRY_HOME`, else `~/.local/share/promptsuite-telemetry` (Linux, macOS) or `%LOCALAPPDATA%\promptsuite-telemetry` (Windows). Set `PROMPTSUITE_TELEMETRY_CAPTURE=off` (or `{"capture": "off"}` in `config.json`) to store only a prompt hash (HMAC-SHA256 keyed by a random per-install `hash_salt` file, so short prompts can't be confirmed by dictionary attack).
- Prompt previews are 200 chars, redacted before truncation. Redaction covers common API keys and tokens (Anthropic, OpenAI-style, GitHub, AWS, Google API keys and OAuth tokens, Slack tokens and webhooks, Hugging Face, npm, Stripe, GitLab), JWTs, bearer and basic `Authorization` headers, private keys, credentials in URLs, and `password`/`token`/`secret`/`api_key` assignments including quoted values. Answer text is never stored.
- The database, `errors.log` and `hash_salt` are created owner-only (`0600`) and the data directories `0700`, independent of your umask. `doctor` checks the database file modes and shows the latest three bounded error-log entries with the full log path and a next step. Reading failures, malformed OTel shapes and hook import failures are logged best-effort; diagnostics never make a hook fail the assistant session.
- **Who and when:** every session stores a `username` and every prompt a UTC `started_at` (also `ended_at`). The username is `PROMPTSUITE_TELEMETRY_USER` if set, otherwise the OS login name (`getpass.getuser()`, works on Linux, macOS and Windows). git `user.name`/`user.email` are not used: they are free text, editable per repository, and not tied to the OS account. The first user seen for a session is kept. Rows from before this feature stay blank rather than guessed. This is local evidence from a file the same user can edit, not a tamper-proof audit log.
- Tokens are the only usage metric; the tool has no prices and computes no money figures. Copilot also reports AI units (`github.copilot.nano_aiu`), kept as a raw count.
- Prompt `status` is one of `open`, `done`, `aborted` (superseded by a newer prompt; a late `Stop` hook for that prompt can still finish it as `done`), `session_ended` (the Claude session ended while it was open; a late `Stop` hook can still finish it as `done`), `incomplete` (a Copilot trace whose root span never arrived within 10 minutes; a late root still sets its final status) or `error` (a failed Copilot turn).
- Copilot export files over 50 MB that are fully imported and have not been written to for 60 seconds are truncated after import, to bound disk use. This runs from `import`, the reports and the MCP read tools, not from hooks.
- Copilot `input_tokens` is assumed to include cached tokens and is normalized to the uncached remainder; verify on a recorded fixture.
- Besides the five planned tables there are three helpers: `tool_calls` (dedupes tool uses for idempotent re-imports), `otel_roots` (root-span totals for the cross-check, logged to `errors.log` on mismatch) and `meta` (small key/value settings such as the views version).
- `dashboard` writes a self-contained report under the local data directory by default. It has no external assets, listener, or network requests, and the file mode is `0600`.
- Dashboard tool failure rates use recorded outcomes from Copilot OTel spans and Claude `tool_result` records; older or incomplete records can remain unknown.
