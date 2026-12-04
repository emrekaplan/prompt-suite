# Changelog

Prompt Suite releases. Each release ships both tools at the versions listed;
their own changes are in [`router/CHANGELOG.md`](router/CHANGELOG.md) and
[`telemetry/CHANGELOG.md`](telemetry/CHANGELOG.md). Versions follow
[Semantic Versioning](https://semver.org/). Releases are tagged `v<version>`
(the version in [`VERSION`](VERSION)).

## [1.0.0] - 2026-12-04

First suite release: one GitHub Release with both tools.

- Prompt Router 1.5.1
- Prompt Telemetry 2.2.0: now on Linux, macOS and Windows (breaking for 1.x users: tokens are the only usage metric and budgets are token caps)

### Release

- One GitHub Release, "Prompt Suite <version>", from a `v<version>` tag, with the router archives (Claude Code and Copilot) and the telemetry wheel and sdist. It replaces the per-tool `router-v*` and `telemetry-v*` releases.

### Docs

- README: install from the release, basic usage for both tools, why the router's token savings can be negative, and a table of what can be turned on and off and how.
