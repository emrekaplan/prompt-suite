# Prompt Suite

[![CI](https://github.com/emrekaplan/prompt-suite/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/emrekaplan/prompt-suite/actions/workflows/ci.yml?query=branch%3Amain)
[![Latest release](https://img.shields.io/endpoint?url=https%3A%2F%2Femrekaplan.github.io%2Fprompt-suite%2Fbadges%2Frelease.json)](https://github.com/emrekaplan/prompt-suite/releases/latest)
[![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-blue)](modules/telemetry/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Works with Claude Code | GitHub Copilot](https://img.shields.io/badge/works%20with-Claude%20Code%20%7C%20GitHub%20Copilot-8A2BE2)](#install)
[![Platforms: Linux | macOS | Windows](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey)](.github/workflows/telemetry-ci.yml)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](modules/telemetry/pyproject.toml)
[![Code style: Ruff](https://img.shields.io/badge/code%20style-ruff-261230)](https://github.com/astral-sh/ruff)
[![Coverage ≥ 97%](https://img.shields.io/badge/coverage-%E2%89%A597%25%20enforced-brightgreen)](.github/workflows/ci.yml)



Prompt Suite combines five features for cutting, compacting, reusing, shielding, and measuring prompts in AI coding assistants. All support Claude Code and GitHub Copilot.

| Folder | What it is | Stack | Docs |
|---|---|---|---|
| [`modules/suite/`](modules/suite/) | **Prompt Suite CLI**: unified installer, lifecycle manager (`init`, `on`/`off`, `status`, `doctor`, `upgrade`, `uninstall`), and router bundle stager. | Python 3.13+, stdlib only | [README](modules/suite/README.md) |
| [`modules/router/`](modules/router/) | **Prompt Router**: plugin that routes each prompt to an eco, balanced or smart model tier. | Markdown plugin, Node tests | [README](modules/router/README.md) |
| [`modules/telemetry/`](modules/telemetry/) | **Prompt Telemetry**: local per-prompt token and latency tracking in SQLite. | Python 3.13+, stdlib only | [README](modules/telemetry/README.md) |
| [`modules/compact/`](modules/compact/) | **Prompt Compact**: deterministic local compaction for tool outputs, pasted logs, and prompts. | Python 3.13+, stdlib only | [README](modules/compact/README.md) |
| [`modules/library/`](modules/library/) | **Prompt Library**: plain-file Markdown prompt templates with variable rendering and Claude/Copilot sync. | Python 3.13+, stdlib only | [README](modules/library/README.md) |
| [`modules/shield/`](modules/shield/) | **Prompt Shield**: deterministic local secret/PII leak blocker and tool-call guardrail. | Python 3.13+, stdlib only | [README](modules/shield/README.md) |

The router estimates savings. Telemetry measures real usage. Compact trims noisy tool outputs and pasted blobs locally with zero LLM calls. Library manages reusable Markdown templates and syncs them natively to Claude Code skills and Copilot prompts. Shield blocks leaked secrets/PII on outbound prompts and guards dangerous tool calls locally with zero raw secrets persisted. None of the modules depend on each other; `prompt-suite` orchestrates them via their CLIs and read-only store checks.

## Install

Get Prompt Suite from the `prompt-suite-<version>.zip` (or `.tar.gz`) asset of the latest [release](https://github.com/emrekaplan/prompt-suite/releases/latest). It is the only install asset and includes all modules: the router packages for Claude Code and Copilot, and the suite, telemetry, compact, library, and shield wheels and sdists.

To check a download first, see [Verify a release download](#verify-a-release-download).

### Prompt Suite CLI (recommended unified setup)

Needs Python 3.13+ (stdlib only, no dependencies). Runs on Linux, macOS and Windows.

```sh
uv tool install ./prompt_suite-<suite-version>-py3-none-any.whl     # suite release wheel
# or from source:
git clone https://github.com/emrekaplan/prompt-suite.git && uv tool install ./prompt-suite/modules/suite

prompt-suite install --from ./prompt-suite-<suite-version>  # or --github to fetch + verify SHA256SUMS
prompt-suite init --apply       # initialize telemetry, compact & shield hooks + sync library templates
prompt-suite on                 # turn on telemetry recording, compact PreToolUse & shield hooks
prompt-suite status             # unified status table across all modules
prompt-suite doctor             # check environment, versions, and module health
prompt-suite dashboard          # write unified single-page HTML dashboard (--serve for live 127.0.0.1 view)
```

All commands accept `--only <mods>`, `--skip <mods>`, and `--json`: see [suite commands](modules/suite/docs/commands.md).

### Prompt Router

| Host | Install | Turn routing on |
|---|---|---|
| Claude Code | `/plugin marketplace add emrekaplan/prompt-suite`, then `/plugin install prompt-router@prompt-suite` | Automatic: the router becomes the default agent |
| Claude Code (release zip) | Extract `prompt-suite-<version>.zip`, then `claude --plugin-dir <extracted folder>/prompt-router-claude-<version>` | Automatic (strategy fixed to `balanced`) |
| Copilot CLI | `copilot plugin install emrekaplan/prompt-suite:modules/router` (or use `--plugin-dir` with the `prompt-router-copilot-<version>` folder inside the suite zip) | `copilot --agent prompt-router`, or `/agent` |
| VS Code Copilot | Install as an agent plugin from this repository | Pick **prompt-router** in the agents dropdown |

Optional, to stop the permission prompt on strategy files: add `"Read(~/.claude/plugins/**)"` to `permissions.allow` in `~/.claude/settings.json`.

### Prompt Telemetry

Needs Python 3.13+ (with SQLite 3.25+, which any current Python has). Runs on Linux, macOS and Windows.

```sh
uv tool install ./prompt_telemetry-<suite-version>-py3-none-any.whl   # suite release wheel
# or from source:
git clone https://github.com/emrekaplan/prompt-suite.git && uv tool install ./prompt-suite/modules/telemetry
# pip works too: pip install <wheel or folder>

prompt-telemetry init --apply   # database + Claude Code and Copilot CLI hooks
prompt-telemetry on             # start recording (off by default)
prompt-telemetry doctor         # check the setup
```

Copilot OTel export, VS Code, the status line and MCP need a few manual lines: see [Set up](modules/telemetry/README.md#set-up).

### Prompt Compact

Needs Python 3.13+ (stdlib only, no dependencies). Runs on Linux, macOS and Windows.

```sh
uv tool install ./prompt_compact-<suite-version>-py3-none-any.whl     # suite release wheel
# or from source:
git clone https://github.com/emrekaplan/prompt-suite.git && uv tool install ./prompt-suite/modules/compact
# pip works too: pip install <wheel or folder>

prompt-compact init --apply     # database + Claude Code and Copilot CLI PreToolUse/guard hooks
prompt-compact on               # enable PreToolUse compaction (off by default)
prompt-compact doctor           # check the setup
```

### Prompt Library

Needs Python 3.13+ (stdlib only, no dependencies). Runs on Linux, macOS and Windows.

```sh
uv tool install ./prompt_library-<suite-version>-py3-none-any.whl     # suite release wheel
# or from source:
git clone https://github.com/emrekaplan/prompt-suite.git && uv tool install ./prompt-suite/modules/library
# pip works too: pip install <wheel or folder>

prompt-library list             # inspect the 8 built-in coding templates
prompt-library sync --apply     # sync pl-<id> skills (Claude Code) & prompts (Copilot)
prompt-library doctor           # verify templates and synced files
```

### Prompt Shield

Needs Python 3.13+ (stdlib only, no dependencies). Runs on Linux, macOS and Windows.

```sh
uv tool install ./prompt_shield-<suite-version>-py3-none-any.whl      # suite release wheel
# or from source:
git clone https://github.com/emrekaplan/prompt-suite.git && uv tool install ./prompt-suite/modules/shield
# pip works too: pip install <wheel or folder>

prompt-shield init --apply      # config + Claude Code and Copilot CLI prompt/tool hooks
prompt-shield on                # enable prompt and tool-call shielding (off by default)
prompt-shield doctor            # verify hooks, config, and PATH
```

### Manual install (no marketplace)

Use the release zip, or a clone of this repository, without any plugin marketplace.

**From the release zip.** Extract `prompt-suite-<version>.zip` from the [latest release](https://github.com/emrekaplan/prompt-suite/releases/latest):

```text
prompt-suite-<version>/
├── prompt-router-claude-<version>/     # Claude Code plugin
├── prompt-router-copilot-<version>/    # Copilot CLI plugin
├── prompt_suite-<version>-py3-none-any.whl (+ .tar.gz)
├── prompt_telemetry-<version>-py3-none-any.whl (+ .tar.gz)
├── prompt_compact-<version>-py3-none-any.whl (+ .tar.gz)
├── prompt_library-<version>-py3-none-any.whl (+ .tar.gz)
└── prompt_shield-<version>-py3-none-any.whl (+ .tar.gz)
```

```sh
# Router
claude  --plugin-dir <extracted>/prompt-router-claude-<version>
copilot --plugin-dir <extracted>/prompt-router-copilot-<version>   # then: copilot --agent prompt-router

# Telemetry
uv tool install <extracted>/prompt_telemetry-<version>-py3-none-any.whl   # or: pip install <the .whl>
prompt-telemetry init --apply && prompt-telemetry on && prompt-telemetry doctor

# Compact
uv tool install <extracted>/prompt_compact-<version>-py3-none-any.whl     # or: pip install <the .whl>
prompt-compact init --apply && prompt-compact on && prompt-compact doctor

# Library
uv tool install <extracted>/prompt_library-<version>-py3-none-any.whl     # or: pip install <the .whl>
prompt-library sync --apply && prompt-library doctor

# Shield
uv tool install <extracted>/prompt_shield-<version>-py3-none-any.whl      # or: pip install <the .whl>
prompt-shield init --apply && prompt-shield on && prompt-shield doctor
```

**From a clone.**

```sh
git clone https://github.com/emrekaplan/prompt-suite.git
claude  --plugin-dir ./prompt-suite/modules/router
copilot --plugin-dir ./prompt-suite/modules/router
uv tool install ./prompt-suite/modules/telemetry
uv tool install ./prompt-suite/modules/compact
uv tool install ./prompt-suite/modules/library
uv tool install ./prompt-suite/modules/shield
```

Notes:

- `--plugin-dir` loads the router for that session only. To always load it, use a shell alias, for example `alias claude='claude --plugin-dir /path/to/prompt-router-claude-<version>'`.
- Without the marketplace, the default strategy is fixed to `balanced`. You can still switch per session with `/prompt-router:strategy <name>`.
- To stop the strategy-file permission prompt, add a `Read(<plugin folder>/**)` rule to `permissions.allow` in `~/.claude/settings.json`.
- The command is `prompt-telemetry`. If your shell says "command not found" after reopening the terminal, run `uv tool update-shell` once (all platforms), then restart the shell. `uv pip install` into a venv only works while that venv is active; use `uv tool install` instead.
- Audit: `prompt-telemetry verify` checks the prompt hash chain; `prompt-telemetry anchor set --file PATH` copies the head outside the data folder ([details](modules/telemetry/docs/integrity.md)).
- The database is `~/.local/share/prompt-telemetry/prompt-telemetry.db` on macOS and Linux (`%LOCALAPPDATA%\prompt-telemetry` on Windows). `prompt-telemetry doctor` prints the data folder.
- To update, extract the new zip and point `--plugin-dir` at the new folder. For telemetry, run `uv tool install --force <new .whl>`; the database upgrades itself.
- The command is `prompt-telemetry` (the old `prompt_telemetry` alias was removed: after upgrading, run `prompt-telemetry init --apply` once so hooks that still use it are updated). If your shell says "command not found" after reopening the terminal, run `uv tool update-shell` once (all platforms), then restart the shell. `uv pip install` into a venv only works while that venv is active; use `uv tool install` instead.
- The database is `~/.local/share/prompt-telemetry/prompt-telemetry.db` on macOS and Linux (`%LOCALAPPDATA%\prompt-telemetry` on Windows). `prompt-telemetry doctor` prints the data folder.
- To update or remove: see [Upgrade and uninstall](#upgrade-and-uninstall).

## Upgrade and uninstall

Both modules are independent: do each part for the module you use. Replace `<version>` with the release number. Before an upgrade, [verify the download](#verify-a-release-download).

### Upgrade

| Module | Command |
|---|---|
| Router, Claude Code (marketplace) | `/plugin marketplace update prompt-suite`, then `/plugin update prompt-router@prompt-suite`, then restart Claude Code. If it finds nothing: `/plugin uninstall prompt-router@prompt-suite`, then install again. |
| Router, Claude Code (release zip) | Extract the new zip and start with `claude --plugin-dir <new folder>/prompt-router-claude-<version>`. Update any alias that holds the old path. Delete the old folder. |
| Router, Copilot CLI (installed) | `copilot plugin update prompt-router` (or `copilot plugin update --all`) |
| Router, Copilot CLI (release zip) | Point `--plugin-dir` at the new `prompt-router-copilot-<version>` folder. |
| Telemetry | `uv tool install --force <new folder>/prompt_telemetry-<version>-py3-none-any.whl`, then `prompt-telemetry init --apply` |

- The `init --apply` after a telemetry upgrade is safe to repeat: it adds only missing hooks, switches hooks that still call the removed `prompt_telemetry` command to `prompt-telemetry`, and prints "already set up" otherwise. Skipping it leaves old hooks pointing at a command that no longer exists, so nothing is recorded.
- Check what is installed with `prompt-telemetry --version` (app and database schema versions) or `prompt-telemetry --info` (locations, size, record counts, hooks, anchor).
- The database schema upgrades itself the first time any `prompt-telemetry` command or hook runs. Prompts and settings are kept. Check with `prompt-telemetry doctor`.
- `--force` matters: the suite numbering restarted below the old telemetry 2.x numbers, so a plain `uv tool upgrade` can skip the new release.

### Uninstall

**Prompt Router**

| Host | Command |
|---|---|
| Claude Code (marketplace) | `/plugin uninstall prompt-router@prompt-suite`, then optionally `/plugin marketplace remove prompt-suite` |
| Claude Code (release zip) | Stop passing `--plugin-dir` (and remove it from any alias), then delete the extracted folder. |
| Copilot CLI (installed) | `copilot plugin uninstall prompt-router` |
| Copilot CLI (release zip) | Stop passing `--plugin-dir`, then delete the extracted folder. |

The router stores nothing outside the plugin folder. If you added the `Read(~/.claude/plugins/**)` permission rule, remove it from `~/.claude/settings.json`.

**Prompt Telemetry**: remove the hooks first and the program second. If you remove the program first, the hooks still point at a missing command.

```sh
prompt-telemetry uninstall          # removes our hooks and status line from Claude Code and Copilot CLI (whichever are installed)
uv tool uninstall prompt-telemetry  # or: pip uninstall prompt-telemetry
```

- `uninstall` changes only entries that run `prompt-telemetry` (or the removed `prompt_telemetry` name). Your other hooks and settings stay; a backup of each changed file is written next to it. A `statusLine` that calls `prompt-telemetry` from your own script is left for you to edit.
- Your data is kept by default. Add `--purge` to delete it too: this is **permanent** and removes every recorded prompt and the evidence of who ran what (it asks you to type `DELETE`; `--yes` skips that in scripts). Export first if you may need it (`prompt-telemetry export`).
- Also unset `COPILOT_OTEL_FILE_EXPORTER_PATH` and remove any `prompt-telemetry` MCP server and VS Code OTel settings you added; `uninstall` does not touch your shell profile or VS Code.
- `uninstall --claude` or `--copilot` limits it to one tool. Leaving the data folder is harmless: a later reinstall picks it up again.

## Basic usage

### Prompt Router (Claude Code)

Prompt as usual. Each answer starts with a routing line, for example
`↳ balanced → eco · Haiku · medium · STE · simple lookup · saved ~-80% in / ~15% out tokens (est.)`.

```text
/prompt-router:strategy              # list strategies, mark the active one
/prompt-router:strategy eco          # switch strategy for this session (balanced, eco, smart, or your own)
/prompt-router:eco <task>            # run one task on a tier, skipping routing (also :balanced, :smart)
```

On Copilot the commands have no prefix: `/strategy`, `/eco`, `/balanced`, `/smart`, `/off`, `/ste`.

### Why token savings can be negative

The routing line's `saved ~<in>% in / ~<out>% out` compares token counts with sending the same prompt straight to one model at medium effort, without the router. A negative number means routing used **more** tokens than that baseline.

- **Input is usually negative.** The router reads your prompt, then the tier it picks reads it again: one delegation is about `~-100% in`, an escalation (two tiers) about `~-200% in`. STE shortens the copy the tier gets (for example `~-80%`). Trivial and direct eco answers have no second read (`~0% in`).
- **Output depends on effort and STE.** `low` effort writes fewer tokens (`~40% out`), `medium` breaks even (`~0%`), `high` writes more (`~-60%`). STE's shorter replies add about 15 points.
- **What the figure leaves out.** It counts only your prompt and the reply. The router's own instructions (about 1.5K tokens) and the context both paths share are not in it, so real input on short prompts is higher. It also ignores which model does the work: routing sends easy tasks to a smaller, faster tier, which the token count cannot show.
- **Measure, don't guess.** The figure is an estimate. `prompt-telemetry routing` shows the measured tokens per tier against your unrouted prompts. A negative result for `smart` is normal there, because hard tasks are bigger.
- **Fewer tokens:** keep STE on, use the `eco` strategy, run known-simple tasks with `/prompt-router:eco <task>` (no router pass), or turn routing off with `/prompt-router:off`.

Formulas and assumptions: [`modules/router/calculation_details.md`](modules/router/calculation_details.md).

### What is recorded (and what is not)

Telemetry records only AI tools that run **on this machine** and call the local hooks:

- **Recorded:** Claude Code (terminal, IDE extensions and the desktop app's Claude Code all read `~/.claude/settings.json` hooks) and GitHub Copilot CLI.
- **Not recorded:** claude.ai in the browser, the desktop app's plain chat, Claude Code on the web and other cloud or remote sessions (they do not read your local settings), Copilot in the browser or IDE chat that does not run the Copilot CLI hooks, and anything on another machine.
- **Copilot tokens** need `COPILOT_OTEL_FILE_EXPORTER_PATH`. Without it, Copilot prompts still appear (after about 10 minutes) but without token data.
- **30-second check:** run `claude -p "say hi"`, then `prompt-telemetry tail`. If it is empty, run `prompt-telemetry doctor`.

### Prompt Telemetry

```sh
prompt-telemetry tail               # last prompts with tokens and latency
prompt-telemetry stats --days 7     # totals; --by day|repo|model|client|tier|session
prompt-telemetry routing            # measured tokens per router tier vs. unrouted prompts
prompt-telemetry budget set --daily 2M --monthly 40M   # token caps (also --repo NAME)
prompt-telemetry dashboard          # local HTML dashboard
prompt-telemetry pr-summary         # AI usage on this branch, for a PR description
```

The dashboard is a static HTML snapshot. To see new data, run `prompt-telemetry dashboard` again and reload the page; see [Dashboard](modules/telemetry/README.md#dashboard) for opening it, filling gaps and scheduled refreshes.

All commands: [telemetry README](modules/telemetry/README.md#commands).

### Prompt Compact

```sh
prompt-compact run -- pytest -q                  # compact noisy command output, exact exit code kept
prompt-compact raw --list && prompt-compact raw  # inspect full raw output from the last 20 failures
prompt-compact text "Could you please ..."       # compact a prompt or pasted log/stack trace/JSON
prompt-compact clip                              # compact clipboard contents in-place (--dry-run to preview)
prompt-compact guard on --max-tokens 2000        # opt-in UserPromptSubmit oversized-paste guardrail
prompt-compact stats --days 7 --by command       # local token-savings breakdown
```

All commands and filter rules: [compact README](modules/compact/README.md) and [filters](modules/compact/docs/filters.md).

### Prompt Library

```sh
prompt-library list                                       # list resolved templates (project > user > builtin)
git diff | prompt-library render code-review              # render with auto-bound stdin (--clip for clipboard)
prompt-library new my-check --scope project --tags review # scaffold a new project template in .prompt-library/
prompt-library lint --strict --max-tokens 400             # validate frontmatter, {{#if}}, vars, and token budget
prompt-library sync --apply                               # sync pl-<id> skills (Claude) & prompts (Copilot)
prompt-library export team.tar.gz && prompt-library import team.tar.gz
```

All commands and template syntax: [library README](modules/library/README.md) and [format](modules/library/docs/format.md).

### Prompt Shield

```sh
prompt-shield scan .                                      # scan files/dirs offline (exits 1 on findings)
prompt-shield scan --staged                               # scan git staged diff (pre-commit check)
prompt-shield scan src/ --sarif > shield.sarif            # SARIF 2.1.0 output for GitHub Code Scanning
prompt-shield redact leak.log -o clean.log --stats        # typed deterministic IDs ([REDACTED:AWS_KEY:1])
prompt-shield clip                                        # redact clipboard in-place (--dry-run to preview)
prompt-shield stats --days 7 --by rule && prompt-shield tail -n 10
```

All commands, presets, and rules: [shield README](modules/shield/README.md) and [rules](modules/shield/docs/rules.md).

## Verify a release download

Every release includes `SHA256SUMS` for `prompt-suite-<version>.zip` and `.tar.gz`. GitHub build-provenance attestations are created only when GitHub supports them for the repository (public, or owned by an organization); on a user-owned private repository the attestation commands below find nothing. To check a downloaded release before using it (needs the [GitHub CLI](https://cli.github.com/)):

```sh
gh release download v<version> --repo emrekaplan/prompt-suite
sha256sum --check SHA256SUMS
while read -r checksum asset; do
  gh attestation verify "$asset" --repo emrekaplan/prompt-suite \
    --signer-workflow github.com/emrekaplan/prompt-suite/.github/workflows/release.yml
done < SHA256SUMS
gh attestation verify SHA256SUMS --repo emrekaplan/prompt-suite \
  --signer-workflow github.com/emrekaplan/prompt-suite/.github/workflows/release.yml
```

The attestations bind each artifact digest to the release workflow that built
it. On systems without `sha256sum`, use the platform's SHA-256 utility with
`SHA256SUMS`.

## Turning features on and off

| Feature | Default | Turn on | Turn off |
|---|---|---|---|
| Router: routing | On (Claude Code); select the agent (Copilot) | `/prompt-router:strategy <id>` | `/prompt-router:off` (this session; all prompts go to balanced) · disable the plugin (always) |
| Router: STE-style writing (shorter prompts and replies) | On | `/prompt-router:ste on` · plugin option `ste` = `on` | `/prompt-router:ste off` · a strategy with `- **STE:** off` |
| Router: strategy | `balanced` | `/plugin configure` → `strategy` (always) · `/prompt-router:strategy <id>` (session) | — |
| Telemetry: recording | **Off** | `prompt-telemetry on` | `prompt-telemetry off` (hooks stay installed; `status` shows the state) |
| Telemetry: prompt previews | On (redacted, 200 chars) | default | `PROMPT_TELEMETRY_CAPTURE=off` or `{"capture": "off"}` in `config.json` (hash only) |
| Telemetry: auto summaries | Off | `prompt-telemetry summary --auto md,json` | `prompt-telemetry summary --auto off` |
| Telemetry: budgets | None | `prompt-telemetry budget set --daily 2M` | `prompt-telemetry budget clear` (or `--daily 0` for one limit) |
| Compact: `PreToolUse` command compaction | **Off** | `prompt-compact on` | `prompt-compact off` (or `PROMPT_COMPACT=0` env bypass) |
| Compact: `UserPromptSubmit` paste guardrail | **Off** | `prompt-compact guard on --max-tokens 2000` | `prompt-compact guard off` (or `PROMPT_COMPACT_GUARD=0`) |
| Compact: prompt preset | `balanced` | `prompt-compact config preset safe\|balanced\|aggressive` | — |
| Library: host sync (`SKILL.md` / `.prompt.md`) | Explicit (`--apply`) | `prompt-library sync --apply` | `prompt-library unsync` (removes only managed files) |
| Library: built-in pack in sync | On (`pl-` prefix) | `prompt-library config builtins on` | `prompt-library config builtins off` (or `--no-builtins`) |
| Shield: prompt & tool-call hooks | **Off** | `prompt-shield on` | `prompt-shield off` (or `PROMPT_SHIELD=0` env bypass) |
| Shield: `PreToolUse` action | `ask` | `prompt-shield config tool-action deny` | `prompt-shield config tool-action ask` |
| Shield: detection preset | `balanced` | `prompt-shield config preset safe\|balanced\|strict` | — |
| Shield: hook failure mode | Fail-open | `prompt-shield config fail-closed on` | `prompt-shield config fail-closed off` |

Details: [router: turning it off](modules/router/README.md#turning-it-off), [STE](modules/router/README.md#ste-style-writing), [telemetry: turning recording off](modules/telemetry/README.md#turning-recording-off), [compact](modules/compact/README.md), [library](modules/library/README.md), [shield](modules/shield/README.md).

## Releases

- One release for the suite, **"Prompt Suite <version>"**. Versioning is unified: the release and all packaged components use the version in [`VERSION`](VERSION). Feature-specific changelogs are in [`modules/suite/CHANGELOG.md`](modules/suite/CHANGELOG.md), [`modules/router/CHANGELOG.md`](modules/router/CHANGELOG.md), [`modules/telemetry/CHANGELOG.md`](modules/telemetry/CHANGELOG.md), [`modules/compact/CHANGELOG.md`](modules/compact/CHANGELOG.md), [`modules/library/CHANGELOG.md`](modules/library/CHANGELOG.md), and [`modules/shield/CHANGELOG.md`](modules/shield/CHANGELOG.md).
- **Upgrading from the old per-feature releases.** Before the suite, the features had their own versions (telemetry up to 2.x, router 1.5.1). The suite numbering restarted (first release 1.3.0), so package managers see the suite release as *older* and may skip it. Reinstall instead of upgrading, once:
  - Telemetry: `uv tool install --force <suite wheel>` or `pip install --force-reinstall <suite wheel>`. Your data and config are kept.
  - Router (Claude Code): if `/plugin update` finds nothing, run `/plugin uninstall prompt-router@prompt-suite`, then `/plugin install prompt-router@prompt-suite`. With `--plugin-dir`, just point it at the new folder.
- **Every merge to `main` that passes validation is released automatically.** [`ci.yml`](.github/workflows/ci.yml) runs on each push to `main`:
  1. **Validate:** router checks and telemetry/compact/library/shield/suite tests/coverage/lint run. The `validate` job passes only if all of them succeeded; on `main` a skipped job also fails it.
  2. **Release** (`needs: validate`) calls [`release.yml`](.github/workflows/release.yml). It works out the version, stamps it into the build, builds `prompt-suite-<version>.zip` and `.tar.gz` with `SHA256SUMS`, attests them where GitHub allows, tags the commit `v<version>` and publishes the GitHub Release.
- **Version.** The `plan` job in `release.yml` takes the highest `v<X.Y.Z>` tag and reads the commits since it:
  - Each commit since that tag (a merge commit counts as its pull request title) is typed, and the highest type wins: breaking → major, feature → minor, anything else → patch. Nothing needs a prefix.
  - [Conventional Commits](https://www.conventionalcommits.org/) win when present: `feat!:` or a `BREAKING CHANGE:` footer → major, `feat:` → minor, any other type (`fix:`, `docs:`, ...) → patch.
  - A title without a prefix is typed by its first word, by [`next-bump.sh`](.github/scripts/next-bump.sh): `Add ...`, `Implement ...`, `Introduce ...`, `Support ...`, `Enable ...`, `Create ...`, `New ...`, `Allow ...`, `Expose ...`, `Show ...`, `Let ...`, `Provide ...` → minor; everything else (`Fix ...`, `Update ...`, `Docs ...`) → patch. A breaking change is never guessed: use `!` or a `BREAKING CHANGE:` footer.
  - No commits to classify: the last digit is incremented (`1.3.0` → `1.3.1`).
  - To choose the version yourself, bump `VERSION` above the last tag in the pull request; it is released as is.
  - A deleted release stays reserved if immutable releases are on: GitHub refuses to create that tag again. On publish the `plan` job claims the tag on the validated commit and, when the name is reserved, takes the next patch instead (`v1.1.0` → `v1.1.1`).
- **Release notes:** the `## [<version>]` section of the suite and module changelogs when present (write it ahead under the version you expect), then the commits since the last tag.
- **Version files on `main`.** The release stamps `VERSION`, the router manifests, and the suite/telemetry/compact/library/shield `__version__` in the build only, so `main` can lag the latest tag until someone bumps them. The tag is the source of truth.
- **Skip a release:** put `[skip release]` in the merge commit message. A re-run of an already released commit does nothing.
- **Pull requests** run the same validation (only for the modules they touch) and, when they touch versioned or release files, a release dry run that uploads the assets as a workflow artifact.
- **Required check on `main`.** Apply [`.github/rulesets/main.json`](.github/rulesets/main.json) once (repository admin; private repositories need GitHub Pro, Team or Enterprise). It requires a pull request and the `validate` check, with the branch up to date:

  ```sh
  gh api -X POST repos/emrekaplan/prompt-suite/rulesets --input .github/rulesets/main.json
  ```

## Repository layout

```text
prompt-suite/
├── modules/                # every module of the suite lives here, one folder each
│   ├── suite/              # Prompt Suite CLI (unified installer & lifecycle manager)
│   ├── router/             # Prompt Router (Claude Code / Copilot plugin)
│   ├── telemetry/          # Prompt Telemetry (Python package)
│   ├── compact/            # Prompt Compact (Python package)
│   ├── library/            # Prompt Library (Python package)
│   └── shield/             # Prompt Shield (Python package)
├── .claude-plugin/         # Claude Code marketplace (points at modules/router)
├── .github/workflows/      # ci.yml (validate → release), per-module CI, release build
├── VERSION, CHANGELOG.md   # suite version and release notes
└── README.md
```

- **All modules live in `modules/<name>/`.** A new module gets its own folder there, with its own README, CHANGELOG, tests and docs. See [Adding a module](#adding-a-module).
- CI: [`ci.yml`](.github/workflows/ci.yml) calls one reusable workflow per module (`suite-ci.yml`, `router-validate.yml`, `telemetry-ci.yml`, `compact-ci.yml`, `library-ci.yml`, `shield-ci.yml`). On pull requests each runs only when `modules/<name>/**` changes; on `main` all run, then the release.
- Each module's package version matches `VERSION`.
- History of both original repositories is preserved under `modules/router/` and `modules/telemetry/` (before the move they were at the repository root). PR numbers in old commit messages refer to the original repositories.

## Adding a module

1. Create `modules/<name>/` with a `README.md`, a `CHANGELOG.md` (a section per suite version) and its tests.
2. Add a reusable CI workflow for it (`on: workflow_call`, `working-directory: modules/<name>`). In [`ci.yml`](.github/workflows/ci.yml), add a path output for `modules/<name>/**` to the `changes` job, a job that calls the workflow, and that job to `validate`'s `needs`.
3. If it ships in the release, add its build and version check to [`release.yml`](.github/workflows/release.yml), including its version file in the stamp step and its changelog in the notes step, and a row to the table at the top of this README.

## License

MIT. See [`LICENSE`](LICENSE).
