# PromptSuite Flightlog Commands

All commands run via `python -m promptsuite_flightlog <command>`.

## Setup & lifecycle

| Command | Description |
|---|---|
| `init [--claude] [--copilot] [--apply]` | Preview or merge Claude Code and Copilot CLI hooks |
| `on` / `off` | Enable or pause recording (writes a lifecycle event into the ledger) |
| `status [--json]` | Show recording state, presets, hooks, head sequence, and anchors |
| `doctor [--json]` | Verify Python >= 3.13, hook integrity, file modes (`0600`/`0700`), ledger chain, and error log |
| `uninstall [--claude] [--copilot] [--purge] [--yes]` | Remove hooks (keeping backups) and optionally purge data |

## Investigation & annotations

| Command | Description |
|---|---|
| `flights [--days N] [--repo NAME] [--pinned] [--limit N] [--json]` | List recorded sessions/flights |
| `timeline <flight_id\|last> [--kind KIND] [--json]` | Print chronological events for a flight |
| `show <seq\|event_id\|last> [--json]` | Inspect one sealed event in full |
| `search <query> [--flight ID] [--kind KIND] [--days N] [--limit N] [--json]` | Search redacted event summaries and payloads |
| `files [--flight ID] [--path SUBSTR] [--days N] [--json]` | Inspect before/after SHA-256 hashes of touched files |
| `stats [--days N] [--json]` | Summarize event, flight, error, and segment totals |
| `mark\|note <message> [--flight ID] [--tag TAG] [--severity info\|warn\|incident] [--json]` | Write a pilot annotation into the hash chain |
| `pin <flight_id\|last> [--reason TEXT] [--tag TAG] [--json]` | Protect a flight from rotation/pruning |
| `unpin <flight_id\|last> [--json]` | Remove legal-hold protection from a flight |

## Verification, anchoring & bundles

| Command | Description |
|---|---|
| `verify [--strict] [--json]` | Verify full ledger hash chain, checkpoints, and anchors |
| `anchor [now \| set (--file PATH \| --git REPO) \| show \| clear] [--json]` | Configure or publish external anchors |
| `bundle [-o PATH] [--flight ID] [--tag TAG] [--repo NAME] [--last] [--since ISO] [--until ISO] [--mode full\|proof-only] [--include-shield] [--sign \| --no-sign] [--json]` | Export verifiable `.zip` evidence bundle |
| `verify-bundle <bundle.zip> [--allowed-signers PATH] [--require-signature] [--json]` | Offline verification of a `.zip` bundle |
| `disclose <seq\|event_id> [-o PATH] [--json]` | Export one event's scrubbed payload for selective disclosure |
| `verify-disclosure <bundle.zip> <disclosure.json> [--json]` | Verify disclosed payload against a `proof-only` bundle |
| `report [--flight ID] [--tag TAG] [--repo NAME] [--last] [--days N] [--format md\|html] [--include-shield] [-o PATH]` | Render Markdown or self-contained HTML timeline |

## Configuration & maintenance

| Command | Description |
|---|---|
| `config [show \| preset minimal\|standard\|forensic \| fail-closed on\|off \| git-checkpoints on\|off \| retention (--max-mb N \| --max-days N) \| signing (--ssh-key PATH \| --allowed-signers PATH \| --clear)] [--json]` | Inspect or update settings |
| `prune [--older-than DAYS] [--max-mb MB] [--dry-run \| --yes] [--json]` | Preview or prune unpinned sealed segments |
| `reindex [--json]` | Rebuild `index.db` from canonical JSONL segments |
