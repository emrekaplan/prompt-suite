# Prompt Compact

Deterministic local compaction for tool outputs, pasted logs, and prompts in Claude Code and GitHub Copilot CLI.

- **Zero extra tokens, zero LLM calls, zero external dependencies:** Python 3.13+ standard library only, runs offline in milliseconds on Linux, macOS and Windows.
- **Two surfaces:**
  1. **Tool & command outputs:** `PreToolUse` hook transparently rewrites allowlisted shell commands (`git`, test runners, search/listing, linters/builds) to `prompt-compact run -- <cmd>` so verbose output is compacted before it enters the model's context. Exact exit codes are preserved; failed runs cache their full raw output in a `0600` ring buffer (`prompt-compact raw`).
  2. **User prompts & pasted blobs:** compact prompts, stack traces, logs, diffs, and large JSON via CLI (`prompt-compact text`, `prompt-compact clip`, stdin pipe) with `safe`, `balanced`, and `aggressive` presets — plus an opt-in `UserPromptSubmit` oversized-paste guardrail (`prompt-compact guard on`).
- **Independent:** does not depend on `modules/router` or `modules/telemetry`; tracks its own local savings in SQLite (`prompt-compact stats`, `prompt-compact tail`).

## Install

```sh
uv tool install ./prompt_compact-<suite-version>-py3-none-any.whl
# or from source:
uv tool install ./modules/compact
# pip works too: pip install ./modules/compact

prompt-compact init --apply   # initialize DB + Claude Code and Copilot CLI hooks
prompt-compact on             # enable PreToolUse compaction (off by default)
prompt-compact doctor         # verify hooks, DB, and config
```

## Quick start

```sh
# Run any command directly with compacted output (exact exit code preserved)
prompt-compact run -- pytest -q
prompt-compact run -- git diff
prompt-compact run --raw -- pytest -q    # bypass compaction for one run

# Recover full raw output from any failed command (last 20 failures cached, 0600)
prompt-compact raw --list
prompt-compact raw                       # latest failure
prompt-compact raw <id>                  # specific failure

# Compact a prompt or pasted log/stack trace/JSON
prompt-compact text "Hi there, could you please inspect \`src/app.py\` in order to fix it?"
pbpaste | prompt-compact text --preset safe --stats
prompt-compact text -f crash.log --diff
prompt-compact clip                      # compact clipboard in-place (--dry-run to preview)

# Opt-in UserPromptSubmit oversized-paste guardrail (off by default)
prompt-compact guard on --max-tokens 2000 --copy
prompt-compact guard off

# Inspect local savings
prompt-compact stats --days 7 --by command
prompt-compact tail -n 20
```

## Safety and protection guarantees

- **Conservative `PreToolUse` allowlist:** rewrites only recognized read/test/search/lint/build commands (including safe leading `cd <dir> &&` and `VAR=val` prefixes). Never rewrites pipes (`|`), redirects (`>`, `<`), heredocs, subshells, semicolons, `||`, interactive commands, or unknown commands.
- **Permission checks preserved:** Claude Code `PreToolUse` returns only `updatedInput` (never `permissionDecision: "allow"`), so normal permission rules still apply.
- **Fail open:** hooks always exit `0` on unexpected errors so a turn is never blocked by a hook crash.
- **Protected regions in prompts:** fenced source code blocks, inline code (`` `...` ``), URLs, file paths, CLI flags (`--flag`), and quoted strings are never modified by prose rules.
- **No untrusted repo dotfiles:** configuration lives strictly in `~/.local/share/prompt-compact/config.json` (`%LOCALAPPDATA%\prompt-compact` on Windows), including per-repo overrides (`prompt-compact config repo <name> ...`).
- **Instant bypass:** set `PROMPT_COMPACT=0` (or `PROMPT_COMPACT_GUARD=0` for the guardrail only).
- **Failure-only raw cache:** passing commands write zero output files to disk; failed runs save raw output (`0600`) to a 20-entry rolling buffer.

See [docs/filters.md](docs/filters.md) for the full allowlist, filter behavior, and preset details.

## Configuration

```sh
prompt-compact config show
prompt-compact config preset safe        # safe | balanced | aggressive
prompt-compact config max-lines 120
prompt-compact config disable "git diff"
prompt-compact config enable "git diff"
prompt-compact config repo my-repo --off
prompt-compact config repo my-repo --preset safe --disable pytest
prompt-compact config repo my-repo --clear
```

## Uninstall

Remove hooks first, then uninstall the package:

```sh
prompt-compact uninstall                 # removes hooks, keeps local stats/config
prompt-compact uninstall --purge         # also deletes local data (asks for DELETE; --yes skips)
uv tool uninstall prompt-compact
```
