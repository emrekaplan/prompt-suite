# Staff Engineer — index

Active features: `prompt-router`, `m4-evals-release`, `ste-style`

- Strategy files follow `docs/STRATEGY_FORMAT.md` (six required sections, ID = filename, first match wins).
- Full Claude model IDs in agent files only; strategies name tiers, never models.
- Copilot agents set both `reasoningEffort` (CLI) and `reasoning-effort` (VS Code).
- Commit style: milestone-prefixed (`M2: ...`), short imperative subjects.
- Evals: `claude plugin eval`, one `case.yaml` per case, free regex graders on the routing line (ADR-001).
