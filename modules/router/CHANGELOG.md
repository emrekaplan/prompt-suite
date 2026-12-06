# Changelog

All notable changes to this plugin are listed here. Versions follow
[Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-12-06

First Prompt Suite release; the router uses the shared suite version. The
numbering restarted at 1.0.0 and replaces the suite-era 1.0.0-1.1.0 entries.

- Router for Claude Code and GitHub Copilot, packaged in the suite bundle with
  SHA-256 checksums and build-provenance attestations where supported.
- Moved under `modules/router/`; checkout-based install paths use that location.
- `scripts/copilot-routing-smoke.js`: an opt-in live check that the Copilot CLI
  delegates to the eco tier with the model in `tiers.json`. Needs a
  Copilot-enabled token; not run in PR CI.

Older versions below were released before the suite and are numbered separately.

## [1.5.1] (before the suite) - 2026-12-04

Ships in Prompt Suite 1.0.0, the first router release; it also contains 1.5.0 (see below).

### Docs

- README and `calculation_details.md` point to Prompt Telemetry for measured
  tokens per tier; telemetry 2.0.0 no longer computes cost.
- The savings estimate defines effort factors for `xhigh` (2.2) and `max` (3.0),
  the other efforts `tiers.json` accepts. Like the others, they are estimates.
- Install steps use `/plugin marketplace add` then `/plugin install
  prompt-router@prompt-suite`, and release downloads point to the Prompt Suite
  release.

### Fixed

- The Claude Code release archive includes `settings.json`, which makes the
  router the default agent. Without it, installs from the archive did not route.

## [1.5.0] (before the suite) - 2026-12-04

### Changed

- Claude Code tiers use model aliases (`haiku`, `sonnet`, `opus`), so new
  models apply without a plugin update. The routing line shows the family,
  for example `Sonnet`. A full model ID can still pin a version.
- The savings estimate counts tokens only, no prices:
  `saved ~<in>% in / ~<out>% out tokens (est.)`. Input is usually negative
  because the tier reads the prompt again. See `calculation_details.md` and
  ADR-006.
- STE stays on by default (`ste` option `auto`, no strategy override);
  the router instructions now say so instead of "opt-in".

### Added

- `tiers.json`: one place for each tier's models and default effort.
  `node scripts/sync-tiers.js` applies it; `--check` reports drift (run in CI).

## [1.4.0] (before the suite) - 2026-11-26

### Changed

- Renamed the `route` skill to `prompt-router`.
- STE style is now on by default. Turn it off with `/prompt-router:ste off`,
  the plugin option `ste` or a strategy `- **STE:** off`.
- Release archives now contain only the install files for Claude Code or
  GitHub Copilot, with separate assets for each host.

### Added

- `/prompt-router:prompt-router [on|off]` turns the routing skill off or on
  for the rest of the session. The default is on.

## [1.3.0] (before the suite) - 2026-11-25

### Changed

- Rewrote the router agents, the `strategy`, `ste`, `route` and `off` skills
  and the strategy files in STE style: short active sentences, one
  instruction each. Markers, the routing line and the savings formulas are
  unchanged.

### Added

- `Release` workflow: a `v*` tag publishes a GitHub Release with a zip and
  tar.gz of the runtime files only.

## [1.2.0] (before the suite) - 2026-10-31

### Added

- Estimated token savings at the end of every routing line, for example
  `· saved ~48% in / ~50% out (est.)`. It compares the routed run with an
  always-Opus 5.5 (medium) baseline, using Anthropic list prices, the effort
  used and, when on, STE. Formulas, assumptions and reference values are in
  `calculation_details.md`.
- Eval case `evals/ste/savings-line`.

## [1.1.0] (before the suite) - 2026-10-28

### Added

- Opt-in STE-style writing: the router rewrites the request in short active
  sentences and asks the tier to reply the same way. Turn it on with
  `/prompt-router:ste on|off`, the `ste` plugin option, or a strategy's
  optional `## Writing style` section. Routing still uses the original prompt.
- ` · STE` marker in the routing line when STE is on.
- STE eval cases in `evals/ste/`.

### Changed

- `docs/PLAN.md` non-goal "no prompt rewriting" now reads "not by default"
  (ADR-002).

## [1.0.0] (before the suite) - 2026-10-28

### Added

- Routing eval suite: 100 labeled prompts in `evals/routing/` (router, eco,
  balanced, smart) run with `claude plugin eval`, with metrics and gates in
  `evals/README.md`.
- `Routing evals` GitHub Actions workflow (manual run) that applies the gates.
- Release checklist in `docs/RELEASE.md`.

### Changed

- The router answers only **questions** itself. Any request to produce or
  change something (code edits, renames, one-liners) is now delegated to a
  tier, even when everything it needs is in the message.

## [0.1.0] (before the suite)

### Added

- Router agent that sends every prompt to an eco, balanced or smart tier, with
  one routing line per reply (Claude Code).
- `balanced`, `eco` and `smart` strategies in a shared Markdown format, plus
  project strategies in `.prompt-router/strategies/`.
- `/prompt-router:strategy` and `/prompt-router:off` session commands, and
  `/prompt-router:eco|balanced|smart` to run one task on a tier.
- GitHub Copilot support (CLI and VS Code).
- Marketplace manifest and plugin icon.
