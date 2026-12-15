# Troubleshooting

Run `python -m promptsuite_telemetry doctor` first. It checks recording state, SQLite support, hooks, Copilot OTel files, file permissions, budgets and recent bounded errors. Fix the reported source or configuration, then rerun the relevant hook/import command.

If reports are missing data, run `python -m promptsuite_telemetry import copilot`, `python -m promptsuite_telemetry import jsonl` (for the fallback store), or `python -m promptsuite_telemetry rescan --all`. A rescan only reads source files that still exist. See the [dashboard data refresh](commands.md#update-the-data) notes for the same workflow.

## No SQLite

Some hand-built Pythons (for example pyenv without the SQLite headers) have no `sqlite3` module. The tool then records Claude Code prompts to `prompts.jsonl` in the data directory instead of failing. Nothing is downloaded or installed for you, because the tool makes no network requests.

- Works: `stats`, `tail`, `show`, `export`, `summary`, `budget`, `statusline`, `doctor`, `on`/`off`/`status`.
- Needs SQLite: Copilot telemetry (its OTel traces are joined in the database), `dashboard`, `timeline`, `waste`, `alerts`, `tools`, `feedback`, `prune`, `rescan` and `mcp`. They exit with a message that says how to fix it.
- Fix: install a Python built with SQLite (`brew install python`, the python.org installer, or for pyenv install `libsqlite3-dev` / `sqlite-devel` and reinstall the version), reinstall the tool with it, then run `python -m promptsuite_telemetry import jsonl`. The file is renamed to `prompts.jsonl.imported` afterwards.
- To use the JSONL store on purpose, set `PROMPTSUITE_TELEMETRY_STORE=jsonl` where hooks and commands run.
