# Prompt Suite

Two small tools for cutting and measuring the token usage of AI coding assistants. Both support Claude Code and GitHub Copilot.

| Folder | What it is | Stack | Docs |
|---|---|---|---|
| [`router/`](router/) | **Prompt Router**: plugin that routes each prompt to an eco, balanced or smart model tier. | Markdown plugin, Node tests | [README](router/README.md) |
| [`telemetry/`](telemetry/) | **Prompt Telemetry**: local per-prompt token and latency tracking in SQLite. | Python 3.11+, stdlib only | [README](telemetry/README.md) |

The router estimates savings. Telemetry measures real usage. They do not depend on each other.

## Install

- **Router (Claude Code):** `/plugin marketplace add emrekaplan/prompt_suite`, then `/plugin install prompt-router@prompt-suite`.
- **Router (Copilot):** see [`router/README.md`](router/README.md).
- **Telemetry:** needs Python 3.11+.

  ```sh
  git clone https://github.com/emrekaplan/prompt_suite.git
  uv tool install ./prompt_suite/telemetry   # or: pip install ./prompt_suite/telemetry
  prompt_telemetry init --apply              # database + Claude Code and Copilot CLI hooks
  prompt_telemetry doctor                    # check the setup
  ```

  Copilot OTel export, VS Code, the status line and MCP need a few manual lines: see [Set up](telemetry/README.md#set-up). Release wheels are on the [Releases](https://github.com/emrekaplan/prompt_suite/releases) page.

## Repository layout

- Each tool keeps its own README, tests, docs and version.
- CI is split by path: `router-validate.yml` and `telemetry-ci.yml` run only when their folder changes.
- Each tool keeps its own version and changelog. The suite has one version too ([`VERSION`](VERSION), [`CHANGELOG.md`](CHANGELOG.md)).
- **One release for the suite.** Pushing a `v<version>` tag runs [`release.yml`](.github/workflows/release.yml). It checks that the tag matches `VERSION` and that every changelog has a section for its current version. Then it runs both tools' tests and publishes a single GitHub Release, **"Prompt Suite <version>"**, with the router archives (Claude Code and Copilot) and the telemetry wheel and sdist. Pull requests that touch the release files, and manual runs, do a dry run that uploads the assets as a workflow artifact.

  ```sh
  # bump VERSION and add a CHANGELOG.md section (plus any tool versions), merge, then:
  git tag v<version> <merge-commit> && git push origin v<version>
  ```

- History of both original repositories is preserved under `router/` and `telemetry/`. PR numbers in old commit messages refer to the original repositories.

## License

MIT. See [`LICENSE`](LICENSE).
