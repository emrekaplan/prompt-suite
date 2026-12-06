# What's new (user-facing summary)

Curated for the site. One section per release, newest first, with only changes
users notice: skip CI, tests, refactors and internal chores. Headings are
`## <version> - <date>` with optional `### Added`, `### Changed`, `### Fixed`.
The site build shows the newest few releases up to the one being deployed.
Technical detail stays in the module changelogs.

## 1.4.0 - 2026-12-07

### Added

- The site shows ready-to-copy install, upgrade and uninstall commands for the current version.
- This "What's new" chapter.

### Changed

- Install steps list the exact file and folder names inside the archive.

## 1.3.0 - 2026-12-06

First Prompt Suite release.

### Added

- One download with both modules: the router for Claude Code and GitHub Copilot, and the telemetry tool, with checksums.
- Telemetry records which user ran each prompt and when.
- `prompt-telemetry verify` checks that recorded prompts were not changed afterwards, and `prompt-telemetry anchor` stores a proof outside the data folder.
- Upgrade and uninstall instructions.

### Changed

- The command is now `prompt-telemetry`. The data folder is renamed automatically on first use.
