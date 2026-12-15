# Prompt Compact

Deterministic local compaction for shell tool outputs, pasted logs, and prompts in **Claude Code** and **GitHub Copilot CLI**. Zero LLM calls, zero external dependencies — Python 3.13+, stdlib-only, runs offline in milliseconds on Linux, macOS, and Windows.

## Usage

### Basics

```sh
python -m prompt_compact run -- pytest -q                  # compact command output (exact exit code preserved)
python -m prompt_compact raw --list && python -m prompt_compact raw  # inspect full 0600 raw output of the last 20 failures
python -m prompt_compact text "Could you please ..."       # compact a prompt, stack trace, log, diff, or JSON
python -m prompt_compact text -f crash.log --diff          # preview compaction diff from a file (or stdin)
python -m prompt_compact clip [--dry-run]                  # compact clipboard contents in-place
python -m prompt_compact stats --days 7 --by command       # local token-savings breakdown (also: tail, doctor [--json])
```

`PreToolUse` rewrites only conservative allowlisted read/test/search/lint/build commands (never pipes, redirects, or unknown commands) and preserves normal host permission checks.

### On / Off

Both hooks are **off** by default.

```sh
python -m prompt_compact on                                # enable PreToolUse command compaction
python -m prompt_compact off                               # disable PreToolUse compaction (env bypass: PROMPT_COMPACT=0)
python -m prompt_compact status [--json]                   # show enabled state, preset, hooks, and savings
python -m prompt_compact guard on --max-tokens 2000        # enable opt-in UserPromptSubmit oversized-paste guardrail (--copy)
python -m prompt_compact guard off                         # disable guardrail (env bypass: PROMPT_COMPACT_GUARD=0)
```

### STE rewrite (opt-in, calls a model)

Off by default. Adds a Simplified Technical English version of your prompt as context in **Claude Code** (not Copilot CLI). Unlike the rest of Prompt Compact it calls a model: a small low-effort one through your own `claude` CLI, so it needs network access and uses a little quota.

```sh
python -m prompt_compact ste on [--model haiku] [--effort low] [--timeout 20]   # enable (needs: python -m prompt_compact init --apply)
python -m prompt_compact ste off                                                # disable (env bypass: PROMPT_COMPACT_STE=0)
```

Fails open, skips slash commands, short prompts and pastes over 8,000 characters, and drops a rewrite that changes code, URLs or paths. It also skips any prompt that contains a secret or PII, so that text never reaches the model. The rewrite runs with `--setting-sources ""` and the tool's bypass variables set, so no user settings or hooks load inside it. The original prompt is never replaced.

### Configuration

User-only configuration lives in `~/.local/share/prompt-compact/config.json` (`%LOCALAPPDATA%\prompt-compact` on Windows); repo dotfiles are never auto-loaded.

```sh
python -m prompt_compact config show
python -m prompt_compact config preset safe|balanced|aggressive   # default: balanced
python -m prompt_compact config max-lines 120
python -m prompt_compact config disable "git diff"                # or: enable "git diff"
python -m prompt_compact config repo my-repo --preset safe --disable pytest   # or --off / --clear
```

## Install, update, and uninstall

### Install

Easiest: `python scripts/install.py` (asks yes/no, installs every tool one by one; uv optional). No `.exe` launcher is created: hooks and commands run `python -m prompt_compact`, so they also work inside the Copilot CLI sandbox ([details](../shield/README.md#copilot-cli-sandbox-hook-failed-0x80070002)). By hand:

```sh
python -m pip install ./prompt_compact-<version>-py3-none-any.whl
python -m prompt_compact init --apply                                   # initialize DB + Claude Code and Copilot CLI hooks
python -m prompt_compact on && python -m prompt_compact doctor
```

### Update

```sh
python -m pip install --force-reinstall ./prompt_compact-<version>-py3-none-any.whl
python -m prompt_compact init --apply                                           # refresh hooks safely
```

### Uninstall

Remove hooks first, then uninstall the package:

```sh
python -m prompt_compact uninstall                 # removes hooks, keeps local stats and config
python -m prompt_compact uninstall --purge         # also deletes local data (asks for DELETE; --yes skips)
python -m pip uninstall prompt-compact
```

## Docs

[Filters & presets](docs/filters.md) · [`CHANGELOG.md`](CHANGELOG.md)
