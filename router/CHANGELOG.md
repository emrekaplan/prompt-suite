# Changelog

All notable changes to this plugin are listed here. Versions follow
[Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-10-28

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

## [0.1.0]

### Added

- Router agent that sends every prompt to an eco, balanced or smart tier, with
  one routing line per reply (Claude Code).
- `balanced`, `eco` and `smart` strategies in a shared Markdown format, plus
  project strategies in `.prompt-router/strategies/`.
- `/prompt-router:strategy` and `/prompt-router:off` session commands, and
  `/prompt-router:eco|balanced|smart` to run one task on a tier.
- GitHub Copilot support (CLI and VS Code).
- Marketplace manifest and plugin icon.
