# Staff Engineer — ste-style

## Patterns to follow
- Session toggles are marker lines printed by a skill with `disable-model-invocation: true`; the router takes the **latest** one (same as `off`/`strategy`).
- `userConfig` entries mirror `strategy` (type string, title, description, default). `${user_config.ste}` is substituted only for installed plugins.
- Both routers stay in sync (Claude Code and Copilot); only host wording differs. Copilot skips the plugin option.
- Strategy format: new optional section goes **after** `## Routing line`; existing six required sections unchanged, so strategy files without it stay valid.
- Evals follow ADR-001: one `case.yaml` per prompt, free regex graders where possible. A case sets STE by putting the marker line at the start of its prompt (the router reads markers from the conversation).

## Cross-cutting
- Rules list is single-sourced in each router file (no duplicate in README beyond a summary).
- Never name models in strategies; STE section only toggles style.
- Release: bump to 1.1.0, update CHANGELOG, extend `docs/RELEASE.md` consistency list (STE rules identical in both routers).
