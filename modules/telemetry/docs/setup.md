# Installation and setup

## Install

Requirements: Python 3.11 or newer (tested on 3.11, 3.12 and 3.13). The tool has no dependencies. It uses the `sqlite3` module that ships with Python, which must link SQLite 3.25 or newer (any current Python does; `prompt-telemetry doctor` checks it); without the module, see [No SQLite](troubleshooting.md#no-sqlite).

Platforms: **Linux, macOS and Windows** (CI runs the tests on all three).

| | Linux / macOS | Windows |
|---|---|---|
| Data folder | `~/.local/share/prompt-telemetry` | `%LOCALAPPDATA%\prompt-telemetry` |
| Privacy of the files | Owner-only modes (`0600` files, `0700` folders) | Your user profile's ACLs (other users can't read it) |
| `prompt-telemetry` on `PATH` (uv) | `~/.local/bin` (run `uv tool update-shell` once if the command is not found) | `%USERPROFILE%\.local\bin` (run `uv tool update-shell` once) |
| Find the full path | `which prompt-telemetry` | `where.exe prompt-telemetry` |

`PROMPT_TELEMETRY_HOME` overrides the data folder on every platform. The database file is `prompt-telemetry.db` inside it; `prompt-telemetry doctor` prints the folder and `prompt-telemetry --info` shows its location, size and contents.

SQLite version by Python source (typical versions; `prompt-telemetry doctor` prints yours):

| Python 3.11+ from | Python | SQLite linked | Works | Database upgrade |
|---|---|---|---|---|
| uv (`uv python install`) | 3.11 – 3.13 | 3.53 (own copy) | ✅ | in place |
| python.org installer (macOS, Windows) | 3.11 – 3.13 | own copy, 3.39+ | ✅ | in place |
| Homebrew (`brew install python`) | 3.11 – 3.13 | Homebrew's, current | ✅ | in place |
| Ubuntu 24.04 / Debian 13 | 3.12 / 3.13 | 3.45 / 3.46 | ✅ | in place |
| Debian 12 | 3.11 | 3.40 | ✅ | in place |
| Amazon Linux 2023 (`python3.11` package) | 3.11 | 3.40 | ✅ | in place |
| RHEL 9 and clones (`python3.11`/`python3.12`) | 3.11 / 3.12 | 3.34 | ✅ | table rebuild |
| Ubuntu 22.04 / 20.04 (deadsnakes PPA) | 3.11+ | 3.37 / 3.31 | ✅ | in place / table rebuild |
| RHEL 8 and clones (`python3.11`/`python3.12`) | 3.11 / 3.12 | 3.26 | ✅ | table rebuild |
| A build linking SQLite older than 3.25 | any | < 3.25 | ❌ `doctor` warns | — |

- **Minimum: SQLite 3.25** (UPSERT needs 3.24, window functions 3.25).
- **3.35+** drops legacy money columns in place; older SQLite versions rebuild those two tables instead (same result).
- Distro Pythons link the system SQLite, so a distro row shows that release's SQLite. uv and python.org Pythons ship their own.
- No `sqlite3` module at all (some pyenv builds): see [No SQLite](troubleshooting.md#no-sqlite).

1. Get the package, either:
   - **Release:** download `prompt_telemetry-<suite-version>-py3-none-any.whl` from the [Prompt Suite release](https://github.com/emrekaplan/prompt-suite/releases/latest), or
   - **Source:** `git clone https://github.com/emrekaplan/prompt-suite.git` and use its `modules/telemetry/` folder.
2. Install it as a command-line tool, with [uv](https://docs.astral.sh/uv/) (recommended) or pip:

   ```sh
   uv tool install ./prompt_telemetry-<suite-version>-py3-none-any.whl   # release wheel
   uv tool install ./prompt-suite/modules/telemetry                        # or from source
   pip install ./prompt-suite/modules/telemetry                            # or with pip
   ```

3. Check that it is on your `PATH`: `prompt-telemetry --help`. Hooks and the status line call it by name, so it must resolve in the environment your editor or terminal starts.

## Set up

### 1. Create the database and hooks

```sh
prompt-telemetry init --apply     # creates the DB and writes the Claude Code and Copilot CLI hook config
prompt-telemetry on               # start recording (off by default)
```

- **Recording is off by default.** A new install records nothing until `prompt-telemetry on`; anything written before that (for example earlier turns of the current session) is skipped. An existing installation with recorded data keeps recording.

- Use `init --claude --apply` or `init --copilot --apply` to set up one client only.
- Plain `init` (no `--apply`) changes nothing: it creates the database and prints the snippets to paste yourself.

What `--apply` writes:

- **Claude Code:** merges the five hooks (`UserPromptSubmit`, `Stop`, `StopFailure`, `SubagentStop`, `SessionEnd`) into `settings.json` in `$CLAUDE_CONFIG_DIR` (default `~/.claude`), at user level, not in a repo. Existing settings and hooks are kept; entries already present are not added twice.
- **Copilot CLI:** writes `hooks/prompt_telemetry.json` in `$COPILOT_HOME` (default `~/.copilot`). These hooks add prompt previews and trigger imports; the token data comes from the OTel export below.
- Before changing a file it saves a copy next to it (`*.bak-<time>`). It refuses to touch a file that is not valid JSON or whose `hooks` has an unexpected shape, and tells you to add the snippet by hand.
- It never edits your shell profile or VS Code settings (which allow comments, so they cannot be rewritten safely). Do steps 2 and 3 yourself.

### 2. Copilot CLI: turn on the OTel file export

Add to your shell profile (`~/.bashrc`, `~/.zshrc`, ...), then open a new terminal:

```sh
export COPILOT_OTEL_FILE_EXPORTER_PATH="$HOME/.local/share/prompt-telemetry/otel/copilot-cli.jsonl"
```

On Windows (PowerShell; it persists for new terminals):

```powershell
[Environment]::SetEnvironmentVariable("COPILOT_OTEL_FILE_EXPORTER_PATH", "$env:LOCALAPPDATA\prompt-telemetry\otel\copilot-cli.jsonl", "User")
```

Leave `COPILOT_OTEL_CAPTURE_CONTENT` unset or off. If you set `PROMPT_TELEMETRY_HOME`, use its `otel/` folder instead (`init --copilot` prints the exact path).

### 3. VS Code Copilot Chat: turn on the OTel file export

Add to your VS Code user `settings.json`, with the path `init --copilot` prints:

```json
{
  "github.copilot.chat.otel.enabled": true,
  "github.copilot.chat.otel.exporterType": "file",
  "github.copilot.chat.otel.outfile": "/home/<you>/.local/share/prompt-telemetry/otel/vscode.jsonl"
}
```

On macOS the path starts with `/Users/<you>/`; on Windows use `C:\\Users\\<you>\\AppData\\Local\\prompt-telemetry\\otel\\vscode.jsonl` (JSON needs doubled backslashes).

### 4. Optional: status line (Claude Code)

Add to `~/.claude/settings.json`:

```json
{ "statusLine": { "type": "command", "command": "prompt-telemetry statusline" } }
```

It prints, for example, `PT today 4.2M tok + 2.5 AIU · session 1.1M tok · last tier eco`. Extra parts appear when they apply:

- `⚠ 2 alerts`: today's prompts that `alerts` flags (far above your own p95 token or tool/model-call count).
- `last turn failed: rate_limit`: the session's latest turn ended on an API error (from the `StopFailure` hook).
- a budget warning (see [Budgets](commands.md#budgets)), or `PT off` while recording is off.

- Today's tokens cover every recorded session and client (Copilot also adds its AI units), unlike Claude Code's own per-session readout.
- Figures update when a turn's `Stop` hook has imported it, so the running turn is not counted yet.
- It opens the database read-only, takes about 30 ms, and prints an empty line instead of an error. A blank line usually means `prompt-telemetry` is not on the `PATH` Claude Code sees: use the full path from `which prompt-telemetry` (`where.exe prompt-telemetry` on Windows).
- A settings file holds one `statusLine`. To keep an existing one, call both from a small script and point `command` at it; each command's output becomes its own line:

  ```sh
  #!/bin/sh
  input=$(cat)
  printf '%s' "$input" | your-existing-statusline
  printf '%s' "$input" | prompt-telemetry statusline
  ```

### 5. Optional: MCP server

Register `prompt-telemetry mcp` in your MCP client to query the data from a chat (see [MCP server](mcp.md#mcp-server)).

### 6. Check the setup

```sh
prompt-telemetry doctor     # hooks, OTel files, recent errors, file permissions, budgets
```

Send one prompt in each client, then run `prompt-telemetry tail` to see it recorded.

## Upgrade and uninstall

- **Upgrade:** `uv tool install --force <new wheel or folder>` (or `pip install --force-reinstall <wheel>`), then `prompt-telemetry init --apply` (safe to repeat; it adds only missing hooks). Use the forced form: the suite numbering restarted, so a plain upgrade can skip the new release. The database upgrades itself the next time any command or hook runs: the schema is versioned (`PRAGMA user_version`). Token counts are kept. SQLite 3.35+ drops legacy columns in place; older SQLite rebuilds those tables instead.
- **Uninstall:** `prompt-telemetry uninstall` removes the hooks and status line from Claude Code settings and the Copilot CLI hooks file, for whichever are installed, and leaves your other hooks alone (a backup of each changed file is written). Then run `uv tool uninstall prompt-telemetry` (or `pip uninstall prompt-telemetry`). Also unset `COPILOT_OTEL_FILE_EXPORTER_PATH` and remove any OTel and MCP settings you added; `uninstall` does not edit your shell profile or VS Code. Data is kept unless you add `--purge`.
- **Removed alias:** the `prompt_telemetry` command no longer exists. Hooks that still call it stop working until you run `prompt-telemetry init --apply`, which rewrites them in place (`uninstall` also removes them under either name).
- **Delete the data (optional, permanent):** `prompt-telemetry uninstall --purge` (asks you to type `DELETE`; `--yes` skips that) or delete the folder by hand. Details: the data folder (`~/.local/share/prompt-telemetry`, `%LOCALAPPDATA%\prompt-telemetry` on Windows, or `$PROMPT_TELEMETRY_HOME`) holds all prompt records and the evidence of who ran what. Uninstalling leaves it in place; delete it only if you are sure, after `prompt-telemetry export` if you may need the data.
