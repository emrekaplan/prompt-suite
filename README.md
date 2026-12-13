# PromptSuite

[![CI](https://github.com/emrekaplan/prompt-suite/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/emrekaplan/prompt-suite/actions/workflows/ci.yml?query=branch%3Amain)
[![Latest release](https://img.shields.io/endpoint?url=https%3A%2F%2Femrekaplan.github.io%2Fprompt-suite%2Fbadges%2Frelease.json)](https://github.com/emrekaplan/prompt-suite/releases/latest)
[![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-blue)](modules/suite/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Works with Claude Code | GitHub Copilot](https://img.shields.io/badge/works%20with-Claude%20Code%20%7C%20GitHub%20Copilot-8A2BE2)](#modules)
[![Platforms: Linux | macOS | Windows](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey)](.github/workflows/ci.yml)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](modules/suite/pyproject.toml)

[Project website](https://lunaai-lab.github.io/prompt-suite/)

A local-first toolkit for **Claude Code** and **GitHub Copilot** designed to cut model costs, trim noisy context, standardize reusable prompts, prevent secret/PII leaks, and measure real token usage — all offline with zero external Python dependencies. Every module lives under [`modules/`](modules/), runs independently on Linux, macOS, and Windows, and ships together in each [PromptSuite release](https://github.com/emrekaplan/prompt-suite/releases/latest).

## Modules

### [PromptSuite CLI](modules/suite/README.md)

Unified installer, lifecycle manager (`install`, `init`, `on`/`off`, `status`, `doctor`, `upgrade`, `uninstall`), router bundle stager, and single-page web dashboard across all modules. See [module README](modules/suite/README.md) for details.

```sh
prompt-suite install --github && prompt-suite init --apply && prompt-suite on
prompt-suite status && prompt-suite doctor
prompt-suite dashboard --serve
```

### [Prompt Router](modules/router/README.md)

Markdown-only plugin that routes each prompt to an `eco`, `balanced`, or `smart` model tier using pluggable strategies and optional STE-style concise writing. See [module README](modules/router/README.md) for details.

```text
/prompt-router:strategy eco              # switch routing strategy (Copilot: /strategy eco)
/prompt-router:eco <task>                # run a single task on a tier (also :balanced, :smart)
/prompt-router:off                       # turn routing off for this session
```

### [Prompt Telemetry](modules/telemetry/README.md)

Local per-prompt token, latency, tool-call, and router-tier tracking in SQLite (`0600`) with budgets, anomaly alerts, PR summaries, MCP server, and HTML dashboard. See [module README](modules/telemetry/README.md) for details.

```sh
prompt-telemetry init --apply && prompt-telemetry on
prompt-telemetry stats --days 7 --by model && prompt-telemetry tail
prompt-telemetry routing && prompt-telemetry dashboard
```

### [Prompt Compact](modules/compact/README.md)

Deterministic local compaction for shell tool outputs (`PreToolUse`), pasted logs, and prompts — zero LLM calls, exact exit codes preserved, and a `0600` raw cache for failed runs. See [module README](modules/compact/README.md) for details.

```sh
prompt-compact init --apply && prompt-compact on
prompt-compact run -- pytest -q && prompt-compact raw
prompt-compact clip && prompt-compact stats --days 7 --by command
```

### [Prompt Library](modules/library/README.md)

Plain-file Markdown prompt templates (`project` > `user` > `builtin`) with declarative variable rendering, CI linting, offline `.tar.gz` sharing, and safe native sync to Claude skills and Copilot prompts. See [module README](modules/library/README.md) for details.

```sh
prompt-library list && prompt-library sync --apply
git diff | prompt-library render code-review --clip
prompt-library lint --strict --max-tokens 400
```

### [Prompt Shield](modules/shield/README.md)

Deterministic local secret/PII leak blocker (`UserPromptSubmit`), dangerous tool-call guardrail (`PreToolUse`), and offline/CI scanner storing zero raw secrets. See [module README](modules/shield/README.md) for details.

```sh
prompt-shield init --apply && prompt-shield on
prompt-shield scan --staged && prompt-shield redact leak.log -o clean.log
prompt-shield stats --days 7 --by rule
```

---

All modules share the unified version in [`VERSION`](VERSION). See [`CHANGELOG.md`](CHANGELOG.md), [GitHub Releases](https://github.com/emrekaplan/prompt-suite/releases/latest), and [`LICENSE`](LICENSE) (MIT).
