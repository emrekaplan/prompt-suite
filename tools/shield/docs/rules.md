# PromptSuite Shield Rules & Presets

## Presets

| Category | `safe` | `balanced` (default) | `strict` | Severity | Override on prompt block |
|---|---|---|---|---|---|
| `secret` (known provider prefixes, PEM keys, JWT, URL creds, auth headers) | On | On | On | `high` | Explicit (`allow`, redact, or `PROMPTSUITE_SHIELD=0`) |
| `secret` (`generic_secret_assign`, placeholder-aware `password=/token=/api_key=`) | Off | On | On | `high` | Explicit |
| `pii_strict` (`credit_card` Luhn-checked, `us_ssn`) | Off | On | On | `medium` | Re-submit unchanged within 60s |
| `pii_extended` (`email_address`, `phone_number`, `ipv4_address`) | Off | Off | On | `medium` | Re-submit unchanged within 60s |
| `entropy` (`high_entropy_token`, Shannon ≥ 4.5, mixed classes) | Off | Off | On | `medium` | Re-submit unchanged within 60s |
| `command` (dangerous/exfil shell commands in `PreToolUse`) | On | On | On | `high`/`medium` | `ask` by default (`deny` opt-in) |
| `path` (sensitive credential files in `PreToolUse`) | On | On | On | `high` | `ask` by default (`deny` opt-in) |

Individual categories can be overridden regardless of preset via `python -m promptsuite_shield config category <name> on|off|default`.

## Redaction Placeholders

Matched spans are replaced with `[REDACTED:<LABEL>:<N>]`, where `<N>` is a deterministic per-run counter per label. If the exact same secret value appears multiple times in one prompt or document, every occurrence receives the same placeholder ID (e.g., `[REDACTED:AWS_KEY:1]`), allowing the assistant to trace equality without seeing the secret.

## Built-in Tool-Call Rules (`PreToolUse`)

- **Shell commands:** `cmd_rm_rf_root`, `cmd_pipe_to_shell`, `cmd_disk_wipe`, `cmd_chmod_777_root`, `cmd_remote_exec_subshell` (command or process substitution of remote content, and download-then-run chains), `cmd_destructive_delete` (`find` with `-delete` on root, home or the working folder, and inline Python `shutil.rmtree`), `cmd_git_force_push` (ignores `--force-with-lease`), `cmd_git_reset_hard`, `cmd_git_clean_fdx`, `cmd_secret_exfil`, `cmd_sensitive_read`, `cmd_skip_permissions` (starts an agent with permission prompts skipped: `--dangerously-skip-permissions`, `--allow-dangerously-skip-permissions`, `--permission-mode bypassPermissions`, `--yolo`, `--allow-all`, `--allow-all-tools`, `--allow-all-paths`, `--allow-all-urls`). Its action follows the `skip_permissions` setting: `block` (default) denies the call, `warn` asks for confirmation instead. Leading `python -m promptsuite_compact run [--raw] --` wrappers are stripped before checking, and shell command strings are also scanned for inline secrets.
- **Sensitive paths:** `path_env_file` (ignores `.env.example`, `.env.sample`, `.env.template`, `.env.dist`), `path_ssh_keys` (ignores `*.pub`), `path_cloud_creds` (`.aws/credentials`, `.aws/config`, `.kube/config`, `gcloud/*credentials*`), `path_private_key_file` (`*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`), `path_package_tokens` (`.netrc`, `.npmrc`, `.pypirc`, `.docker/config.json`, `.git-credentials`). `path_persistence_config` (write and edit only: shell startup files such as `.bashrc` and `.zshrc`, `.git/hooks/*`, `.claude/settings*.json`, `.copilot/hooks/*`).
- **Write payloads:** `Write`, `Edit`, and `MultiEdit` (Claude Code) and `create`, `edit`, and `write_file` (Copilot CLI) have written text scanned against active secret/PII rules.

## Custom Rules

Add custom regex rules to your user-owned config:

```sh
python -m promptsuite_shield rules add internal_key \
  --category secret \
  --severity high \
  --label INTERNAL_KEY \
  --pattern 'INT_[A-Za-z0-9]{24}' \
  --description "Internal service token"
```
