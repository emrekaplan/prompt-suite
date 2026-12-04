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
- Releases are tagged and versioned per tool: `router-v<version>` and `telemetry-v<version>`. Each tag runs that tool's release workflow (`router-release.yml`, `telemetry-release.yml`), which publishes a GitHub Release titled under the suite: "Prompt Suite · Router <version>" or "Prompt Suite · Telemetry <version>".
- History of both original repositories is preserved under `router/` and `telemetry/`. PR numbers in old commit messages refer to the original repositories.

## License

MIT. See [`LICENSE`](LICENSE).
