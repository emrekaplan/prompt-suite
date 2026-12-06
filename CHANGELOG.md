# Changelog

Prompt Suite releases use one shared version for every feature and package;
feature changes are recorded in [`modules/router/CHANGELOG.md`](modules/router/CHANGELOG.md) and
[`modules/telemetry/CHANGELOG.md`](modules/telemetry/CHANGELOG.md). Versions follow
[Semantic Versioning](https://semver.org/). Releases are tagged `v<version>`
(the version in [`VERSION`](VERSION)). Since 1.1.0 every merge to `main` that
passes validation is released automatically; see "Releases" in the README.

## [1.1.0] - 2026-12-06

### Added

- Automatic releases: every push to `main` runs the new `CI` workflow. Its
  `release` job runs only after the `validate` gate (router and telemetry
  checks) passes, then tags the commit `v<version>` and
  publishes the GitHub Release. The version comes from Conventional Commits
  since the last tag (breaking → major, `feat` → minor, otherwise patch); without
  Conventional Commits the last digit is incremented. A `VERSION` bumped above
  the last tag is released as is. Add `[skip release]` to a merge commit
  message to skip its release.
- `.github/rulesets/main.json`: ruleset requiring pull requests and the
  `validate` check on `main`.
- Releases publish only the suite bundle, `prompt-suite-<version>.zip` and
  `prompt-suite-<version>.tar.gz`, with `SHA256SUMS`. The router archives and
  the telemetry wheel and sdist are inside the bundle, no longer separate assets.
- Build-provenance attestations are created where GitHub supports them, and no
  longer block a release on a user-owned private repository.
- Release workflows publish `SHA256SUMS` for the release assets.
- Pull-request and manual release dry runs validate the complete artifact set
  and checksums without publishing a release or attestations.
- All directly used GitHub Actions are pinned to immutable commit SHAs.

### Changed

- The repository is now `emrekaplan/prompt-suite` (was `prompt_suite`). Docs,
  plugin manifests and install commands use the new name; a fresh clone goes to
  `./prompt-suite/`. GitHub redirects the old URLs.
- README: release checksum and attestation checks moved to their own
  "Verify a release download" section after Basic usage.

## [1.0.2] - 2026-12-04

### Changed

- Modules moved under `modules/`: `router/` → `modules/router/`, `telemetry/` → `modules/telemetry/`. New modules go in `modules/<name>/`. Install paths from a checkout change accordingly: `uv tool install ./prompt_suite/modules/telemetry`, `copilot plugin install emrekaplan/prompt-suite:modules/router`, `--plugin-dir /path/to/prompt_suite/modules/router`. The Claude Code marketplace (`/plugin install prompt-router@prompt-suite`) and the release assets are unchanged.

### Added

- README: "Manual install (no marketplace)" section covering the release zip and a clone, with `--plugin-dir`, wheel install, and update notes.
- README: how to run the telemetry dashboard and keep its data up to date (regenerate, `import`, `rescan`, scheduled refresh).

### Fixed

- Telemetry: recording no longer turns itself on when a command other than `init` (`stats`, `tail`, `doctor`, `budget`, ...) creates the database on a new install. It stays off until `prompt_telemetry on`.
- Telemetry: a budget limit below 1 token (`daily_tokens = 0.5`), `inf` or `nan` is rejected instead of crashing `budget` and `summary` with a division by zero.
- Telemetry: `import jsonl` counts only the prompts it added, and leaves prompts already in the database unchanged instead of overwriting their status, route and timing.
- Telemetry (Windows, JSONL store): the lock gives up after 3 seconds and logs it, instead of retrying forever while another process holds `jsonl.lock` (hooks have a 5-second timeout).
- Changelogs: references to the pre-move `router/` and `telemetry/` changelog paths now point to the sections below.
- Release workflow: the artifact step is named for what it does (dry run on pull requests and manual runs).
- README: upgrading from the old per-feature releases (telemetry 2.x, router 1.5.1) needs a forced reinstall, because the suite numbering restarted at 1.0.0.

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
