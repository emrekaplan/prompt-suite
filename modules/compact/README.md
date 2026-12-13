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
prompt-compact stats --days 7 --by command       # local token-savings breakdown (also: tail, doctor)
```

`PreToolUse` rewrites only conservative allowlisted read/test/search/lint/build commands (never pipes, redirects, or unknown commands) and preserves normal host permission checks.

### On / Off

Both hooks are **off** by default.

```sh
prompt-compact on                                # enable PreToolUse command compaction
prompt-compact off                               # disable PreToolUse compaction (env bypass: PROMPT_COMPACT=0)
prompt-compact status                            # show enabled state, preset, hooks, and savings
prompt-compact guard on --max-tokens 2000        # enable opt-in UserPromptSubmit oversized-paste guardrail (--copy)
prompt-compact guard off                         # disable guardrail (env bypass: PROMPT_COMPACT_GUARD=0)
```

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
uv tool install ./prompt_compact-<version>-py3-none-any.whl   # or: uv tool install ./modules/compact (pip also works)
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
