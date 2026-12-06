# Prompt Suite

[![Telemetry tests](https://github.com/emrekaplan/prompt-suite/actions/workflows/telemetry-ci.yml/badge.svg?branch=main)](https://github.com/emrekaplan/prompt-suite/actions/workflows/telemetry-ci.yml?query=branch%3Amain)
[![Release build](https://github.com/emrekaplan/prompt-suite/actions/workflows/release.yml/badge.svg?event=push)](https://github.com/emrekaplan/prompt-suite/actions/workflows/release.yml?query=event%3Apush)
[![Latest release](https://img.shields.io/badge/release-v1.0.2-blue)](https://github.com/emrekaplan/prompt-suite/releases/latest)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](modules/telemetry/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Works with Claude Code | GitHub Copilot](https://img.shields.io/badge/works%20with-Claude%20Code%20%7C%20GitHub%20Copilot-8A2BE2)](#install)
[![Platforms: Linux | macOS | Windows](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey)](.github/workflows/telemetry-ci.yml)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](modules/telemetry/pyproject.toml)
[![Code style: Ruff](https://img.shields.io/badge/code%20style-ruff-261230)](https://github.com/astral-sh/ruff)
[![Coverage ≥ 90%](https://img.shields.io/badge/coverage-%E2%89%A590%25-brightgreen)](modules/telemetry/tests/check_coverage.py)



Prompt Suite combines two features for cutting and measuring the token usage of AI coding assistants. Both support Claude Code and GitHub Copilot.

| Folder | What it is | Stack | Docs |
|---|---|---|---|
| [`modules/router/`](modules/router/) | **Prompt Router**: plugin that routes each prompt to an eco, balanced or smart model tier. | Markdown plugin, Node tests | [README](modules/router/README.md) |
| [`modules/telemetry/`](modules/telemetry/) | **Prompt Telemetry**: local per-prompt token and latency tracking in SQLite. | Python 3.11+, stdlib only | [README](modules/telemetry/README.md) |

The router estimates savings. Telemetry measures real usage. They do not depend on each other.

## Install

Get Prompt Suite from the `prompt-suite-<version>.zip` asset of the latest [release](https://github.com/emrekaplan/prompt-suite/releases/latest). The suite ZIP includes both features; individual install assets are also available.

To check a download first, see [Verify a release download](#verify-a-release-download).

### Prompt Router

| Host | Install | Turn routing on |
|---|---|---|
| Claude Code | `/plugin marketplace add emrekaplan/prompt-suite`, then `/plugin install prompt-router@prompt-suite` | Automatic: the router becomes the default agent |
| Claude Code (release zip) | Extract `prompt-suite-<version>.zip`, then `claude --plugin-dir <extracted folder>/prompt-router-claude-<version>` | Automatic (strategy fixed to `balanced`) |
| Copilot CLI | `copilot plugin install emrekaplan/prompt-suite:modules/router` (or use `--plugin-dir` with the `prompt-router-copilot-<version>` folder inside the suite zip) | `copilot --agent prompt-router`, or `/agent` |
| VS Code Copilot | Install as an agent plugin from this repository | Pick **prompt-router** in the agents dropdown |

Optional, to stop the permission prompt on strategy files: add `"Read(~/.claude/plugins/**)"` to `permissions.allow` in `~/.claude/settings.json`.

### Prompt Telemetry

Needs Python 3.11+ (with SQLite 3.25+, which any current Python has). Runs on Linux, macOS and Windows.

```sh
uv tool install ./prompt_telemetry-<suite-version>-py3-none-any.whl   # suite release wheel
# or from source:
git clone https://github.com/emrekaplan/prompt-suite.git && uv tool install ./prompt-suite/modules/telemetry
# pip works too: pip install <wheel or folder>

prompt_telemetry init --apply   # database + Claude Code and Copilot CLI hooks
prompt_telemetry on             # start recording (off by default)
prompt_telemetry doctor         # check the setup
```

Copilot OTel export, VS Code, the status line and MCP need a few manual lines: see [Set up](modules/telemetry/README.md#set-up).

### Manual install (no marketplace)

Use the release zip, or a clone of this repository, without any plugin marketplace.

**From the release zip.** Extract `prompt-suite-<version>.zip` from the [latest release](https://github.com/emrekaplan/prompt-suite/releases/latest):

```text
prompt-suite-<version>/
├── prompt-router-claude-<version>/     # Claude Code plugin
├── prompt-router-copilot-<version>/    # Copilot CLI plugin
└── prompt_telemetry-<version>-py3-none-any.whl (+ .tar.gz)
```

```sh
# Router
claude  --plugin-dir <extracted>/prompt-router-claude-<version>
copilot --plugin-dir <extracted>/prompt-router-copilot-<version>   # then: copilot --agent prompt-router

# Telemetry
uv tool install <extracted>/prompt_telemetry-<version>-py3-none-any.whl   # or: pip install <the .whl>
prompt_telemetry init --apply && prompt_telemetry on && prompt_telemetry doctor
```

**From a clone.**

```sh
git clone https://github.com/emrekaplan/prompt-suite.git
claude  --plugin-dir ./prompt-suite/modules/router
copilot --plugin-dir ./prompt-suite/modules/router
uv tool install ./prompt-suite/modules/telemetry
```

Notes:

- `--plugin-dir` loads the router for that session only. To always load it, use a shell alias, for example `alias claude='claude --plugin-dir /path/to/prompt-router-claude-<version>'`.
- Without the marketplace, the default strategy is fixed to `balanced`. You can still switch per session with `/prompt-router:strategy <name>`.
- To stop the strategy-file permission prompt, add a `Read(<plugin folder>/**)` rule to `permissions.allow` in `~/.claude/settings.json`.
- On Windows, run `uv tool update-shell` once so `prompt_telemetry` is on `PATH`.
- To update, extract the new zip and point `--plugin-dir` at the new folder. For telemetry, run `uv tool install --force <new .whl>`; the database upgrades itself.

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

Formulas and assumptions: [`modules/router/calculation_details.md`](modules/router/calculation_details.md).

### Prompt Telemetry

```sh
prompt_telemetry tail               # last prompts with tokens and latency
prompt_telemetry stats --days 7     # totals; --by day|repo|model|client|tier|session
prompt_telemetry routing            # measured tokens per router tier vs. unrouted prompts
prompt_telemetry budget set --daily 2M --monthly 40M   # token caps (also --repo NAME)
prompt_telemetry dashboard          # local HTML dashboard
prompt_telemetry pr-summary         # AI usage on this branch, for a PR description
```

The dashboard is a static HTML snapshot. To see new data, run `prompt_telemetry dashboard` again and reload the page; see [Dashboard](modules/telemetry/README.md#dashboard) for opening it, filling gaps and scheduled refreshes.

All commands: [telemetry README](modules/telemetry/README.md#commands).

## Verify a release download

Every release includes `SHA256SUMS`, which covers all install assets, and a GitHub build-provenance attestation for each asset. (Releases after 1.0.2; 1.0.2 has neither.) To check a downloaded release before using it (needs the [GitHub CLI](https://cli.github.com/)):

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
| Telemetry: recording | **Off** | `prompt_telemetry on` | `prompt_telemetry off` (hooks stay installed; `status` shows the state) |
| Telemetry: prompt previews | On (redacted, 200 chars) | default | `PROMPT_TELEMETRY_CAPTURE=off` or `{"capture": "off"}` in `config.json` (hash only) |
| Telemetry: auto summaries | Off | `prompt_telemetry summary --auto md,json` | `prompt_telemetry summary --auto off` |
| Telemetry: budgets | None | `prompt_telemetry budget set --daily 2M` | `prompt_telemetry budget clear` (or `--daily 0` for one limit) |

Details: [router: turning it off](modules/router/README.md#turning-it-off), [STE](modules/router/README.md#ste-style-writing), [telemetry: turning recording off](modules/telemetry/README.md#turning-recording-off).

## Releases

- One release for the suite, **"Prompt Suite <version>"**. Versioning is unified: the release and all packaged components use the version in [`VERSION`](VERSION). Feature-specific changelogs are in [`modules/router/CHANGELOG.md`](modules/router/CHANGELOG.md) and [`modules/telemetry/CHANGELOG.md`](modules/telemetry/CHANGELOG.md).
- **Upgrading from the old per-feature releases.** Before the suite, the features had their own versions (telemetry up to 2.x, router 1.5.1). The suite restarted at 1.0.0, so package managers see the suite release as *older* and may skip it. Reinstall instead of upgrading, once:
  - Telemetry: `uv tool install --force <suite wheel>` or `pip install --force-reinstall <suite wheel>`. Your data and config are kept.
  - Router (Claude Code): if `/plugin update` finds nothing, run `/plugin uninstall prompt-router@prompt-suite`, then `/plugin install prompt-router@prompt-suite`. With `--plugin-dir`, just point it at the new folder.
- Pushing a `v<version>` tag runs [`release.yml`](.github/workflows/release.yml). It checks that the tag, all package versions and the README release badge match `VERSION`, and that every changelog has a section for that version; then it runs both features' tests, validates the complete seven-asset install set, and verifies `SHA256SUMS`. It publishes a common ZIP containing their install packages, alongside individual assets, `SHA256SUMS`, and GitHub build-provenance attestations. Pull requests that touch the release files, and manual runs, perform the same checks and build as a dry run, then upload the results as a workflow artifact without publishing a release or attestations.

  ```sh
  # bump VERSION, align package metadata and the README release badge, add changelog sections, merge, then:
  git tag v<version> <merge-commit> && git push origin v<version>
  ```

## Repository layout

```text
prompt-suite/
├── modules/                # every module of the suite lives here, one folder each
│   ├── router/             # Prompt Router (Claude Code / Copilot plugin)
│   └── telemetry/          # Prompt Telemetry (Python package)
├── .claude-plugin/         # Claude Code marketplace (points at modules/router)
├── .github/workflows/      # per-module CI + one suite release
├── VERSION, CHANGELOG.md   # suite version and release notes
└── README.md
```

- **All modules live in `modules/<name>/`.** A new module gets its own folder there, with its own README, CHANGELOG, tests and docs. See [Adding a module](#adding-a-module).
- CI is split by path: `router-validate.yml` runs on `modules/router/**`, `telemetry-ci.yml` on `modules/telemetry/**`.
- Each module's package version matches `VERSION`.
- History of both original repositories is preserved under `modules/router/` and `modules/telemetry/` (before the move they were at the repository root). PR numbers in old commit messages refer to the original repositories.

## Adding a module

1. Create `modules/<name>/` with a `README.md`, a `CHANGELOG.md` (a section per suite version) and its tests.
2. Add a CI workflow scoped to it: `paths: ['modules/<name>/**', ...]` and `working-directory: modules/<name>`.
3. If it ships in the release, add its build, version check and changelog section to [`release.yml`](.github/workflows/release.yml), and a row to the table at the top of this README.

## License

MIT. See [`LICENSE`](LICENSE).
