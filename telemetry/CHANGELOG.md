# Changelog

All notable changes to Prompt Telemetry are listed here. Versions follow
[Semantic Versioning](https://semver.org/). Releases are tagged `telemetry-v<version>`.

## [1.1.0] - 2026-12-03

### Added

- GitHub Release workflow: pushing a `telemetry-v<version>` tag runs the tests and publishes the wheel and sdist.
- `prompt_telemetry hook copilot <event>`: the Copilot hook snippet from `init --copilot` now passes the event name. Re-run `init --copilot` to pick it up; old snippets still work.
- MCP `daily_spend` returns `ai_units`.
- New prompt status `incomplete`: a Copilot trace whose root span never arrived within 10 minutes.

### Changed

- `stats`, `dashboard` and MCP `daily_spend` count whole local calendar days (`--days 1` = today), so the oldest day is no longer partial.
- The MCP server negotiates the protocol version (2024-11-05 to 2025-11-25) instead of always answering 2024-11-05.
- `waste` treats sessions that write to the 1-hour cache as having a 1-hour cache lifetime, so rebuilds after a 5-60 minute gap count as "while live" for them.
- CI pins `ruff` and `mypy`.

### Fixed

- `tail` no longer lists Copilot hook placeholder rows and rejects `-n` below 1.
- An async Claude `Stop` hook that runs after the next prompt is submitted closes the right prompt as `done`.
- Per-call tool counts no longer drop tool uses split across import batches.
- The MCP server no longer truncates Copilot export files.
- `serverInfo.version` follows the package version.

## [1.0.0]

Version imported into the Prompt Suite monorepo. It was never published as a GitHub Release.
