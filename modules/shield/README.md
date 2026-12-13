# Prompt Shield

Deterministic local secret/PII leak blocker and tool-call guardrail for Claude Code and GitHub Copilot CLI.

- **Zero extra tokens, zero LLM calls, zero external dependencies:** Python 3.13+ standard library only, runs offline in milliseconds on Linux, macOS, and Windows.
- **Three surfaces:**
  1. **Outbound prompts (`UserPromptSubmit` / `userPromptSubmitted`):** blocks leaked secrets and optional PII before prompts leave your machine, saving a redacted copy (`0600`, optionally copied to clipboard) with typed deterministic IDs (`[REDACTED:AWS_KEY:1]`). High-confidence secrets require explicit redaction, allowlisting, or `PROMPT_SHIELD=0`; medium/PII findings allow re-submitting unchanged within 60s.
  2. **Tool calls (`PreToolUse` / `preToolUse`):** guards dangerous/exfiltration shell commands (unwrapping `prompt-compact run --` if present), sensitive file paths (`.env`, `~/.ssh/**`, `~/.aws/**`, private keys), and secrets in `Write`/`Edit` payloads. Forces **`ask`** confirmation by default (never returns `allow`), with opt-in **`deny`** globally or per rule.
  3. **Standalone CLI & CI (`scan`, `redact`, `clip`):** scan files, recursive directories, stdin, or `git diff --cached` (`--staged`) with text, `--json`, and `--sarif` output; redact files/stdin/clipboard offline.
- **Zero raw secrets stored:** event history uses an append-only `0600` JSONL log (`events.jsonl`, no SQLite DB) containing metadata and keyed HMAC-SHA256 fingerprints only.
- **Independent:** does not depend on `modules/router`, `modules/telemetry`, `modules/compact`, or `modules/library`.

## Install

```sh
uv tool install ./prompt_shield-<suite-version>-py3-none-any.whl
# or from source:
uv tool install ./modules/shield
# pip works too: pip install ./modules/shield

prompt-shield init --apply   # initialize config + Claude Code and Copilot CLI hooks
prompt-shield on             # enable prompt + tool-call shielding (off by default)
prompt-shield doctor         # verify hooks, config, and PATH
```

## Quick start

```sh
# Offline & CI scanning (exits 1 when findings are detected)
prompt-shield scan .
prompt-shield scan --staged                 # git pre-commit check
prompt-shield scan src/ --sarif > shield.sarif
cat payload.txt | prompt-shield scan --json

# Deterministic redaction with typed per-run IDs ([REDACTED:AWS_KEY:1])
prompt-shield redact leak.log -o clean.log --stats
prompt-shield clip --dry-run                # preview clipboard redaction
prompt-shield clip                          # redact clipboard in-place

# Inspect logged guard events (metadata + HMAC fingerprints only)
prompt-shield stats --days 7 --by rule
prompt-shield tail -n 20
prompt-shield prune --days 30
```

## Safety and trust guarantees

- **User-only configuration:** all settings, custom regex rules, and per-repo allowlists live strictly in `~/.local/share/prompt-shield/config.json` (`%LOCALAPPDATA%\prompt-shield\config.json` on Windows). Untrusted repository dotfiles are never auto-loaded.
- **Never weakens host permissions:** `PreToolUse` returns only `ask` (default) or `deny` (opt-in) — never `allow`.
- **Fail-open by default:** unexpected hook errors are logged to `0600` `errors.log` and exit `0` so host updates never brick sessions. Opt into fail-closed behavior with `prompt-shield config fail-closed on`.
- **Zero raw secrets on disk:** `events.jsonl` stores only rule metadata and a 16-hex keyed HMAC-SHA256 fingerprint; `last-redacted.txt` holds only the redacted prompt; `retry-state.json` holds only a keyed HMAC hash and expiry.
- **Instant bypass:** set `PROMPT_SHIELD=0` to disable hooks for one command or session.

See [docs/rules.md](docs/rules.md) for the built-in rule catalog, preset matrix, and custom rule syntax.

## Configuration & allowlists

```sh
prompt-shield config show
prompt-shield config preset strict                  # safe | balanced (default) | strict
prompt-shield config tool-action deny               # ask (default) | deny
prompt-shield config rule-action cmd_rm_rf_root deny
prompt-shield config surface tools off              # disable one surface while keeping the other on
prompt-shield config category pii_extended on       # enable emails/phones/IPs on balanced preset
prompt-shield config copy on                        # auto-copy redacted prompt to clipboard on block
prompt-shield config fail-closed on                 # block/ask if a hook hits an internal error
prompt-shield config repo my-repo --preset safe

# Custom rules & false-positive allowlists
prompt-shield rules list --all
prompt-shield rules add corp_token --pattern 'CORP_[A-Z0-9]{24}' --label CORP_TOKEN
prompt-shield allow add --fingerprint a1b2c3d4e5f60708
prompt-shield allow add --repo my-repo --path 'tests/fixtures/**'
```

## Uninstall

Remove hooks first, then uninstall the package:

```sh
prompt-shield uninstall                 # removes hooks, keeps config and events.jsonl
prompt-shield uninstall --purge         # also deletes local data (asks for DELETE; --yes skips)
uv tool uninstall prompt-shield
```
