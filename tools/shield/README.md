# Prompt Shield

Deterministic local secret/PII leak blocker and tool-call guardrail for **Claude Code** and **GitHub Copilot CLI**. Zero LLM calls, zero raw secrets stored (append-only `0600` JSONL log with keyed HMAC-SHA256 fingerprints), Python 3.13+, stdlib-only, runs offline on Linux, macOS, and Windows.

## Usage

### Basics

```sh
prompt-shield scan .                             # scan files/dirs offline (exits 1 on findings)
prompt-shield scan --staged                      # scan git staged diff (pre-commit check)
prompt-shield scan src/ --sarif > shield.sarif   # SARIF 2.1.0 output (also --json, stdin)
prompt-shield redact leak.log -o clean.log       # deterministic typed IDs ([REDACTED:AWS_KEY:1])
prompt-shield clip [--dry-run]                   # redact clipboard contents in-place
prompt-shield stats --days 7 --by rule           # event summary (also: tail, prune --older-than 30 [--dry-run], doctor)
```

Active hooks guard outbound prompts (`UserPromptSubmit` blocks secrets/PII and saves a `0600` redacted copy) and tool calls (`PreToolUse` guards dangerous commands, sensitive paths, and secret writes using `ask` by default, never `allow`).

### On / Off

Prompt and tool-call hooks are **off** by default.

```sh
prompt-shield on                                 # enable prompt and tool-call shielding
prompt-shield off                                # disable shielding (env bypass: PROMPT_SHIELD=0)
prompt-shield status                             # show enabled state, preset, surfaces, and hooks
prompt-shield config surface tools off           # disable one surface only (prompts | tools)
```

### Configuration

User-only configuration lives in `~/.local/share/prompt-shield/config.json` (`%LOCALAPPDATA%\prompt-shield` on Windows); repo dotfiles are never auto-loaded.

```sh
prompt-shield config show
prompt-shield config preset safe|balanced|strict         # default: balanced
prompt-shield config tool-action ask|deny                # default: ask (or per-rule: config rule-action <id> deny)
prompt-shield config fail-closed on|off                  # default: off (fail-open)
prompt-shield config copy on|off                         # auto-copy redacted prompt on block
prompt-shield config category pii_extended on|off        # enable emails/phones/IPs on balanced preset
prompt-shield config repo my-repo --preset safe
prompt-shield rules add corp_token --pattern 'CORP_[A-Z0-9]{24}' --label CORP_TOKEN   # also: rules list|remove
prompt-shield allow add --fingerprint <id>               # or: --repo my-repo --path 'tests/fixtures/**'
```

## Install, update, and uninstall

### Install

```sh
uv tool install ./prompt_shield-<version>-py3-none-any.whl   # or: uv tool install ./tools/shield (pip also works)
prompt-shield init --apply                                   # create config + Claude Code and Copilot CLI hooks
prompt-shield on && prompt-shield doctor
```

### Update

```sh
uv tool install --force ./prompt_shield-<version>-py3-none-any.whl   # or: pip install --force-reinstall ...
prompt-shield init --apply                                           # refresh hooks safely
```

### Uninstall

Remove hooks first, then uninstall the package:

```sh
prompt-shield uninstall                  # removes hooks, keeps config and events.jsonl
prompt-shield uninstall --purge          # also deletes local data (asks for DELETE; --yes skips)
uv tool uninstall prompt-shield          # or: pip uninstall prompt-shield
```

## Docs

[Rules & presets](docs/rules.md) · [`CHANGELOG.md`](CHANGELOG.md)
