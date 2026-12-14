# Changelog

PromptSuite releases use one shared version for every feature and package;
feature changes are recorded in [`tools/suite/CHANGELOG.md`](tools/suite/CHANGELOG.md),
[`tools/router/CHANGELOG.md`](tools/router/CHANGELOG.md),
[`tools/telemetry/CHANGELOG.md`](tools/telemetry/CHANGELOG.md),
[`tools/compact/CHANGELOG.md`](tools/compact/CHANGELOG.md),
[`tools/library/CHANGELOG.md`](tools/library/CHANGELOG.md),
[`tools/shield/CHANGELOG.md`](tools/shield/CHANGELOG.md), and
[`tools/estimate/CHANGELOG.md`](tools/estimate/CHANGELOG.md). Versions follow
[Semantic Versioning](https://semver.org/). Releases are tagged `v<version>`
(the version in [`VERSION`](VERSION)). Every merge to `main` that passes
validation is released automatically.

## [Unreleased]

### Changed

- Docs now match the shipped behaviour: the `PROMPT_TELEMETRY=0` bypass values (Telemetry), the secret/PII skip and isolated run of Compact STE, and the router's Claude Code and Copilot instructions checked for parity.

## [1.3.0] - 2026-12-06

First PromptSuite release. The numbering was restarted (the next release is 1.3.0, above the earlier names GitHub keeps reserved) and earlier
tags and releases were removed; this entry replaces the pre-restart history.

- One GitHub Release, "PromptSuite <version>", from a `v<version>` tag, with the
  suite bundle (`prompt-suite-<version>.zip` and `.tar.gz`) and `SHA256SUMS`.
  The bundle holds both features: the router host packages and the telemetry
  wheel and sdist.
- Automatic releases: every push to `main` that passes the `validate` gate is
  tagged and released. The version comes from Conventional Commits since the
  last tag (breaking → major, `feat` → minor, otherwise patch); a `VERSION`
  above the last tag is released as is. `[skip release]` in a merge commit
  message skips the release.
- `.github/rulesets/main.json`: ruleset requiring pull requests and the
  `validate` check on `main`.
- Build-provenance attestations where GitHub supports them; dry runs on pull
  requests validate the full artifact set; GitHub Actions pinned to SHAs.
- Versions are typed automatically: Conventional Commits when present, otherwise the
  wording of the commit or pull request title (`Add ...` → minor, anything else → patch;
  breaking changes only via `!` or a `BREAKING CHANGE:` footer).
- GitHub Pages site with the release downloads; README badges (release,
  coverage) kept accurate by the release pipeline.
- Modules live under `modules/` (`modules/router/`, `modules/telemetry/`).
- Telemetry records which user ran each prompt (`PROMPT_TELEMETRY_USER`, else
  the OS login).
