# PromptSuite

[![CI](https://github.com/lunaai-lab/prompt-suite/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/lunaai-lab/prompt-suite/actions/workflows/ci.yml?query=branch%3Amain)
[![Latest release](https://img.shields.io/endpoint?url=https%3A%2F%2Flunaai-lab.github.io%2Fprompt-suite%2Fbadges%2Frelease.json)](https://github.com/lunaai-lab/prompt-suite/releases/latest)
[![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-blue)](tools/suite/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Works with Claude Code | GitHub Copilot](https://img.shields.io/badge/works%20with-Claude%20Code%20%7C%20GitHub%20Copilot-8A2BE2)](#tools)
[![Platforms: Linux | macOS | Windows](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey)](.github/workflows/ci.yml)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](tools/suite/pyproject.toml)

[Project website](https://lunaai-lab.github.io/prompt-suite/)

A local-first toolkit for **Claude Code** and **GitHub Copilot** designed to cut model costs, trim noisy context, standardize reusable prompts, prevent secret/PII leaks, and forecast and measure real token usage — all offline with zero external Python dependencies. Every tool lives under [`tools/`](tools/), runs independently on Linux, macOS, and Windows, and ships together in each [PromptSuite release](https://github.com/lunaai-lab/prompt-suite/releases/latest).

## Tools

### [PromptSuite CLI](tools/suite/README.md)

Unified installer, lifecycle manager (`install`, `init`, `on`/`off`, `status`, `doctor`, `upgrade`, `uninstall`), router bundle stager, and Mission Control (`prompt-suite control`, web or terminal UI) across all tools. Mission Control starts read-only and unlocks actions with a one-time code. See [tool README](tools/suite/README.md) for details.

```sh
prompt-suite install --github && prompt-suite init --apply && prompt-suite on
prompt-suite status && prompt-suite doctor
prompt-suite control --open
```

#### Verify the download

Compare the archive's SHA-256 against the matching line in `SHA256SUMS` (case does not matter):

```sh
sha256sum -c SHA256SUMS --ignore-missing      # Linux
shasum -a 256 -c SHA256SUMS --ignore-missing  # macOS
```

```powershell
Get-FileHash .\prompt-suite-<version>.zip -Algorithm SHA256   # Windows PowerShell
certutil -hashfile prompt-suite-<version>.zip SHA256          # Windows cmd
```

Then unzip (Windows: `Expand-Archive .\prompt-suite-<version>.zip .` or `tar -xf`) and install with `uv tool install` or, without uv, `py -3.13 -m pip install --user <wheel>` (macOS/Linux: `python3 -m pip install --user <wheel>`). See [install without uv](tools/suite/README.md#without-uv-pip-or-pipx).

### [Prompt Router](tools/router/README.md)

Markdown-only plugin that routes each prompt to an `eco`, `balanced`, or `smart` model tier using pluggable strategies and optional STE-style concise writing. See [tool README](tools/router/README.md) for details.

```text
/prompt-router:strategy eco              # switch routing strategy (Copilot: /strategy eco)
/prompt-router:eco <task>                # run a single task on a tier (also :balanced, :smart)
/prompt-router:off                       # turn routing off for this session
```

### [Prompt Telemetry](tools/telemetry/README.md)

Local per-prompt token, latency, tool-call, and router-tier tracking in SQLite (`0600`) with budgets, anomaly alerts, PR summaries, MCP server, and HTML dashboard. See [tool README](tools/telemetry/README.md) for details.

```sh
prompt-telemetry init --apply && prompt-telemetry on
prompt-telemetry stats --days 7 --by model && prompt-telemetry tail --json
prompt-telemetry routing && prompt-telemetry dashboard
```

### [Prompt Compact](tools/compact/README.md)

Deterministic local compaction for shell tool outputs (`PreToolUse`), pasted logs, and prompts — zero LLM calls, exact exit codes preserved, and a `0600` raw cache for failed runs. An optional STE rewrite (`prompt-compact ste on`) calls a small model and is off by default. See [tool README](tools/compact/README.md) for details.

```sh
prompt-compact init --apply && prompt-compact on
prompt-compact run -- pytest -q && prompt-compact raw
prompt-compact clip && prompt-compact stats --days 7 --by command
```

### [Prompt Library](tools/library/README.md)

Plain-file Markdown prompt templates (`project` > `user` > `builtin`) with declarative variable rendering, CI linting, offline `.tar.gz` sharing, and safe native sync to Claude skills and Copilot prompts. See [tool README](tools/library/README.md) for details.

```sh
prompt-library list && prompt-library sync --apply
git diff | prompt-library render code-review --clip
prompt-library lint --strict --max-tokens 400
```

### [Prompt Shield](tools/shield/README.md)

Deterministic local secret/PII leak blocker (`UserPromptSubmit`), dangerous tool-call guardrail (`PreToolUse`), and offline/CI scanner storing zero raw secrets. See [tool README](tools/shield/README.md) for details.

```sh
prompt-shield init --apply && prompt-shield on
prompt-shield scan --staged && prompt-shield redact leak.log -o clean.log
prompt-shield stats --days 7 --by rule && prompt-shield prune --older-than 30 --dry-run
```

### [Prompt Estimate](tools/estimate/README.md)

Deterministic local pre-flight full-turn token estimator: cached vs fresh input, a predicted output and tool-loop range, and projected context-window fill, with advisory-only hooks (off by default), self-calibration from your own actuals, and CI gates. Tokens and percentages only, no prompt text stored. See [tool README](tools/estimate/README.md) for details.

```sh
prompt-estimate init --apply && prompt-estimate on
prompt-estimate calculate "refactor @src/app.py" --effort high --max-context-pct 60
prompt-estimate context --host both && prompt-estimate stats --days 30
```

---

See [`CHANGELOG.md`](CHANGELOG.md), [GitHub Releases](https://github.com/lunaai-lab/prompt-suite/releases/latest), and [`LICENSE`](LICENSE) (MIT).
