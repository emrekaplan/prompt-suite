# Prompt Compact

Deterministic local compaction for shell tool outputs, pasted logs, and prompts in **Claude Code** and **GitHub Copilot CLI**. Zero LLM calls, zero external dependencies — Python 3.13+, stdlib-only, runs offline in milliseconds on Linux, macOS, and Windows.

## Usage

### Basics

```sh
prompt-compact run -- pytest -q                  # compact command output (exact exit code preserved)
prompt-compact raw --list && prompt-compact raw  # inspect full 0600 raw output of the last 20 failures
prompt-compact text "Could you please ..."       # compact a prompt, stack trace, log, diff, or JSON
prompt-compact text -f crash.log --diff          # preview compaction diff from a file (or stdin)
prompt-compact clip [--dry-run]                  # compact clipboard contents in-place
prompt-compact stats --days 7 --by command       # local token-savings breakdown (also: tail, doctor [--json])
```

`PreToolUse` rewrites only conservative allowlisted read/test/search/lint/build commands (never pipes, redirects, or unknown commands) and preserves normal host permission checks.

### On / Off

Both hooks are **off** by default.

```sh
prompt-compact on                                # enable PreToolUse command compaction
prompt-compact off                               # disable PreToolUse compaction (env bypass: PROMPT_COMPACT=0)
prompt-compact status [--json]                   # show enabled state, preset, hooks, and savings
prompt-compact guard on --max-tokens 2000        # enable opt-in UserPromptSubmit oversized-paste guardrail (--copy)
prompt-compact guard off                         # disable guardrail (env bypass: PROMPT_COMPACT_GUARD=0)
```

### STE rewrite (opt-in, calls a model)

Off by default. Adds a Simplified Technical English version of your prompt as context in **Claude Code** (not Copilot CLI). Unlike the rest of Prompt Compact it calls a model: a small low-effort one through your own `claude` CLI, so it needs network access and uses a little quota.

```sh
prompt-compact ste on [--model haiku] [--effort low] [--timeout 20]   # enable (needs: prompt-compact init --apply)
prompt-compact ste off                                                # disable (env bypass: PROMPT_COMPACT_STE=0)
```

Fails open, skips slash commands, short prompts and pastes over 8,000 characters, and drops a rewrite that changes code, URLs or paths. It also skips any prompt that contains a secret or PII, so that text never reaches the model. The rewrite runs with `--setting-sources ""` and the tool's bypass variables set, so no user settings or hooks load inside it. The original prompt is never replaced.

### Configuration

User-only configuration lives in `~/.local/share/prompt-compact/config.json` (`%LOCALAPPDATA%\prompt-compact` on Windows); repo dotfiles are never auto-loaded.

```sh
prompt-compact config show
prompt-compact config preset safe|balanced|aggressive   # default: balanced
prompt-compact config max-lines 120
prompt-compact config disable "git diff"                # or: enable "git diff"
prompt-compact config repo my-repo --preset safe --disable pytest   # or --off / --clear
```

## Install, update, and uninstall

### Install

```sh
uv tool install ./prompt_compact-<version>-py3-none-any.whl   # or: uv tool install ./tools/compact (pip also works)
prompt-compact init --apply                                   # initialize DB + Claude Code and Copilot CLI hooks
prompt-compact on && prompt-compact doctor
```

### Update

```sh
uv tool install --force ./prompt_compact-<version>-py3-none-any.whl   # or: pip install --force-reinstall ...
prompt-compact init --apply                                           # refresh hooks safely
```

### Uninstall

Remove hooks first, then uninstall the package:

```sh
prompt-compact uninstall                 # removes hooks, keeps local stats and config
prompt-compact uninstall --purge         # also deletes local data (asks for DELETE; --yes skips)
uv tool uninstall prompt-compact         # or: pip uninstall prompt-compact
```

## Docs

[Filters & presets](docs/filters.md) · [`CHANGELOG.md`](CHANGELOG.md)
