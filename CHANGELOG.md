# Changelog

Prompt Suite releases use one shared version for every feature and package;
feature changes are recorded in [`router/CHANGELOG.md`](router/CHANGELOG.md) and
[`telemetry/CHANGELOG.md`](telemetry/CHANGELOG.md). Versions follow
[Semantic Versioning](https://semver.org/). Releases are tagged `v<version>`
(the version in [`VERSION`](VERSION)).

## [1.0.1] - 2026-12-04

Release both Prompt Suite features together in a common ZIP, with matching
suite and package versions.

## [1.0.0] - 2026-12-04

First Prompt Suite release: one GitHub Release with both features, using the
shared suite version 1.0.0. Earlier feature history is preserved in each
feature's changelog.

### Release

- One GitHub Release, "Prompt Suite <version>", from a `v<version>` tag, with a common ZIP containing both features and their individual install assets. It replaces the per-tool `router-v*` and `telemetry-v*` releases.

### Docs

- README: install from the release, basic usage for both tools, why the router's token savings can be negative, and a table of what can be turned on and off and how.
