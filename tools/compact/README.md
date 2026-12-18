# PromptSuite Compact

Deterministic local compaction for shell tool outputs, pasted logs, and prompts in **Claude Code** and **GitHub Copilot CLI**. Zero LLM calls, zero external dependencies: Python 3.10+, stdlib-only, runs offline in milliseconds on Linux, macOS, and Windows.

Every command runs as `python -m promptsuite_compact <command>`. Use the absolute interpreter path if `python` on your `PATH` is a different Python.

## Usage

### Global flags

| Flag | Explanation |
|---|---|
| `-V`, `--version` | Print the program and schema version. Works even when the database is unreadable. |
| `--info` | Print install, data, hook and usage info. Add `--json` for JSON. |

### Compacting command output: `run`

```sh
python -m promptsuite_compact run -- pytest -q                 # run the command and print compacted output; the exit code is kept
python -m promptsuite_compact run --raw -- git status          # bypass compaction, pass raw output through
python -m promptsuite_compact run --max-lines 60 -- npm test   # override the line limit for this run
```

Everything after `--` is the command. Failed runs save the full output to a `0600` raw cache so you can inspect it with `raw`.

### Inspecting raw failures: `raw`

```sh
python -m promptsuite_compact raw --list      # list cached failure outputs, newest first
python -m promptsuite_compact raw             # print the latest failure's full output
python -m promptsuite_compact raw <raw_id>    # print one failure by its ID
```

### Compacting pasted text: `text`

```sh
python -m promptsuite_compact text "Could you please ..."             # compact a prompt given as arguments
python -m promptsuite_compact text -f crash.log --diff               # show a unified diff of the change
cat build.log | python -m promptsuite_compact text --stats            # read stdin; print savings to stderr
python -m promptsuite_compact text -f big.log --preset aggressive --no-record
```

- `-f`, `--file` reads from a file. Without a prompt or file, `text` reads stdin.
- `--preset safe|balanced|aggressive` overrides the default preset for this run.
- `--stats` prints token savings to stderr. `--diff` prints a diff instead of the compacted text.
- `--no-record` skips writing the event to the local statistics database.

### Clipboard: `clip`

```sh
python -m promptsuite_compact clip [--preset P] [--stats] [--diff] [--dry-run]   # compact the clipboard in place
```

`--dry-run` previews the result without changing the clipboard.

### Recording state and health: `on`, `off`, `status`, `doctor`, `tail`, `stats`

Both hooks are **off** after install.

```sh
python -m promptsuite_compact on                    # enable PreToolUse command compaction
python -m promptsuite_compact off                   # disable it (one-off bypass: PROMPTSUITE_COMPACT=0)
python -m promptsuite_compact status [--json]       # enabled state, preset, hooks and savings summary
python -m promptsuite_compact doctor [--json]       # check the database, config and hook health
python -m promptsuite_compact tail [-n 20] [--json] # recent compaction events
python -m promptsuite_compact stats [--days N] [--by surface|command|repo|day] [--json]   # token-savings totals
```

`PreToolUse` rewrites only conservative allowlisted read, test, search, lint and build commands. It never rewrites pipes, redirects or unknown commands, and it keeps the host's normal permission checks.

### Oversized-paste guardrail: `guard`

Opt-in `UserPromptSubmit` check that warns about very large pastes.

```sh
python -m promptsuite_compact guard status [--json]
python -m promptsuite_compact guard on [--max-tokens 2000] [--preset P] [--copy | --no-copy]
python -m promptsuite_compact guard off             # one-off bypass: PROMPTSUITE_COMPACT_GUARD=0
```

`--copy` also copies the compacted prompt to the clipboard. `--no-copy` turns that off again.

### Opt-in STE rewrite: `ste` (calls a model)

Off by default. Adds a Simplified Technical English version of your prompt as context in **Claude Code** (not Copilot CLI). Unlike the rest of Compact, it calls a model: a small, low-effort one through your own `claude` CLI, so it needs network access and uses a little quota.

```sh
python -m promptsuite_compact ste status
python -m promptsuite_compact ste on [--model haiku] [--effort low] [--timeout 20]   # needs `init --apply` first
python -m promptsuite_compact ste off                                                  # one-off bypass: PROMPTSUITE_COMPACT_STE=0
```

It fails open, skips slash commands, short prompts and pastes over 8,000 characters, and drops a rewrite that changes code, URLs or paths. It skips any prompt that contains a secret or PII, so that text never reaches the model. The original prompt is never replaced.

### Configuration: `config`

User-only settings live in `~/.local/share/promptsuite-compact/config.json` (`%LOCALAPPDATA%\promptsuite-compact` on Windows). Repository dotfiles are never loaded automatically.

```sh
python -m promptsuite_compact config show                              # print config.json
python -m promptsuite_compact config preset safe|balanced|aggressive   # default: balanced
python -m promptsuite_compact config max-lines 120                     # default line limit
python -m promptsuite_compact config disable "git diff"                # stop rewriting a command or family
python -m promptsuite_compact config enable "git diff"                 # re-enable it
python -m promptsuite_compact config repo my-repo --preset safe --disable pytest   # per-repo overrides
python -m promptsuite_compact config repo my-repo --on|--off|--max-lines 80|--clear
```

## Install, update, and uninstall

### Install

Easiest: `python scripts/install.py` (asks yes/no, installs every tool one by one; uv optional). No `.exe` launcher is created: hooks and commands run `python -m promptsuite_compact`, so they also work inside the Copilot CLI sandbox ([details](../shield/README.md#copilot-cli-sandbox-hook-failed-0x80070002)). By hand:

```sh
python -m pip install ./promptsuite_compact-<version>-py3-none-any.whl
python -m promptsuite_compact init --apply          # create the database and write Claude Code and Copilot CLI hooks
python -m promptsuite_compact on && python -m promptsuite_compact doctor
```

`init` without `--apply` only shows what it would write. `--claude` or `--copilot` limits it to one host.

### Update

```sh
python -m pip install --force-reinstall ./promptsuite_compact-<version>-py3-none-any.whl
python -m promptsuite_compact init --apply          # refresh hooks
```

### Uninstall

Remove hooks first, then the package:

```sh
python -m promptsuite_compact uninstall [--claude] [--copilot]     # removes hooks, keeps stats and config
python -m promptsuite_compact uninstall --purge --yes              # also deletes local data
python -m pip uninstall promptsuite-compact
```

## Docs

[Filters & presets](docs/filters.md) · [`CHANGELOG.md`](CHANGELOG.md)
