# Prompt Suite

Prompt Suite combines two features for cutting and measuring the token usage of AI coding assistants. Both support Claude Code and GitHub Copilot.

| Folder | What it is | Stack | Docs |
|---|---|---|---|
| [`router/`](router/) | **Prompt Router**: plugin that routes each prompt to an eco, balanced or smart model tier. | Markdown plugin, Node tests | [README](router/README.md) |
| [`telemetry/`](telemetry/) | **Prompt Telemetry**: local per-prompt token and latency tracking in SQLite. | Python 3.11+, stdlib only | [README](telemetry/README.md) |

The router estimates savings. Telemetry measures real usage. They do not depend on each other.

## Install

Get Prompt Suite from the `prompt-suite-<version>.zip` asset of the latest [release](https://github.com/emrekaplan/prompt_suite/releases/latest). The suite ZIP includes both features; individual install assets are also available.

### Prompt Router

| Host | Install | Turn routing on |
|---|---|---|
| Claude Code | `/plugin marketplace add emrekaplan/prompt_suite`, then `/plugin install prompt-router@prompt-suite` | Automatic: the router becomes the default agent |
| Claude Code (release zip) | Extract `prompt-suite-<version>.zip`, then `claude --plugin-dir <extracted folder>/prompt-router-claude-<version>` | Automatic (strategy fixed to `balanced`) |
| Copilot CLI | `copilot plugin install emrekaplan/prompt_suite:router` (or use `--plugin-dir` with the `prompt-router-copilot-<version>` folder inside the suite zip) | `copilot --agent prompt-router`, or `/agent` |
| VS Code Copilot | Install as an agent plugin from this repository | Pick **prompt-router** in the agents dropdown |

Optional, to stop the permission prompt on strategy files: add `"Read(~/.claude/plugins/**)"` to `permissions.allow` in `~/.claude/settings.json`.

### Prompt Telemetry

Needs Python 3.11+ (with SQLite 3.25+, which any current Python has). Runs on Linux, macOS and Windows.

```sh
uv tool install ./prompt_telemetry-<suite-version>-py3-none-any.whl   # suite release wheel
# or from source:
git clone https://github.com/emrekaplan/prompt_suite.git && uv tool install ./prompt_suite/telemetry
# pip works too: pip install <wheel or folder>

prompt_telemetry init --apply   # database + Claude Code and Copilot CLI hooks
prompt_telemetry on             # start recording (off by default)
prompt_telemetry doctor         # check the setup
```

Copilot OTel export, VS Code, the status line and MCP need a few manual lines: see [Set up](telemetry/README.md#set-up).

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
- **Measure, don't guess.** The figure is an estimate. `prompt_telemetry routing` shows the measured tokens per tier against your unrouted prompts. A negative result for `smart` is normal there, because hard tasks are bigger.
- **Fewer tokens:** keep STE on, use the `eco` strategy, run known-simple tasks with `/prompt-router:eco <task>` (no router pass), or turn routing off with `/prompt-router:off`.

Formulas and assumptions: [`router/calculation_details.md`](router/calculation_details.md).

### Prompt Telemetry

```sh
prompt_telemetry tail               # last prompts with tokens and latency
prompt_telemetry stats --days 7     # totals; --by day|repo|model|client|tier|session
prompt_telemetry routing            # measured tokens per router tier vs. unrouted prompts
prompt_telemetry budget set --daily 2M --monthly 40M   # token caps (also --repo NAME)
prompt_telemetry dashboard          # local HTML dashboard
prompt_telemetry pr-summary         # AI usage on this branch, for a PR description
```

All commands: [telemetry README](telemetry/README.md#commands).

## Turning features on and off

| Feature | Default | Turn on | Turn off |
|---|---|---|---|
| Router: routing | On (Claude Code); select the agent (Copilot) | `/prompt-router:strategy <id>` | `/prompt-router:off` (this session; all prompts go to balanced) · disable the plugin (always) |
| Router: STE-style writing (shorter prompts and replies) | On | `/prompt-router:ste on` · plugin option `ste` = `on` | `/prompt-router:ste off` · a strategy with `- **STE:** off` |
| Router: strategy | `balanced` | `/plugin configure` → `strategy` (always) · `/prompt-router:strategy <id>` (session) | — |
| Telemetry: recording | **Off** | `prompt_telemetry on` | `prompt_telemetry off` (hooks stay installed; `status` shows the state) |
| Telemetry: prompt previews | On (redacted, 200 chars) | default | `PROMPT_TELEMETRY_CAPTURE=off` or `{"capture": "off"}` in `config.json` (hash only) |
| Telemetry: auto summaries | Off | `prompt_telemetry summary --auto md,json` | `prompt_telemetry summary --auto off` |
| Telemetry: budgets | None | `prompt_telemetry budget set --daily 2M` | `prompt_telemetry budget clear` (or `--daily 0` for one limit) |

Details: [router: turning it off](router/README.md#turning-it-off), [STE](router/README.md#ste-style-writing), [telemetry: turning recording off](telemetry/README.md#turning-recording-off).

## Releases

- One release for the suite, **"Prompt Suite <version>"**. Versioning is unified: the release and all packaged components use the version in [`VERSION`](VERSION). Feature-specific changelogs are in [`router/CHANGELOG.md`](router/CHANGELOG.md) and [`telemetry/CHANGELOG.md`](telemetry/CHANGELOG.md).
- Pushing a `v<version>` tag runs [`release.yml`](.github/workflows/release.yml). It checks that the tag and all package versions match `VERSION`, and that every changelog has a section for that version; then it runs both features' tests and publishes a common ZIP containing their install packages, alongside individual assets. Pull requests that touch the release files, and manual runs, do a dry run that uploads the assets as a workflow artifact.

  ```sh
  # bump VERSION, align package metadata, and add changelog sections, merge, then:
  git tag v<version> <merge-commit> && git push origin v<version>
  ```

## Repository layout

- CI is split by path: `router-validate.yml` and `telemetry-ci.yml` run only when their folder changes.
- Each feature has its own README, tests, docs and changelog; package versions match `VERSION`.
- History of both original repositories is preserved under `router/` and `telemetry/`. PR numbers in old commit messages refer to the original repositories.

## License

MIT. See [`LICENSE`](LICENSE).
