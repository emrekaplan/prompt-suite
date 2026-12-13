# SDE — m4-evals-release

**Date:** 2026-10-28 · ADR-001

## Built
- `evals/routing/<label>/<slug>/case.yaml`: 100 cases (router 20, eco 27, balanced 28, smart 25; 12 `smoke`). Graders: format, one-line, tier, tier-effort, no-under-route, no-escalation, no-delegation (router only).
- `evals/README.md`: run command, grader table, jq metrics, gates, adding a case.
- `.github/workflows/evals.yml`: `workflow_dispatch` (tag, cost cap), Claude Code pinned to 2.1.312, jq gate step, results artifact. Needs `ANTHROPIC_API_KEY`.
- `docs/RELEASE.md`, `CHANGELOG.md`, manifests at 1.0.0, README development note.

## Deviations
- Router trivial definition changed (owner decision "A"): only questions are trivial; requests to produce or change something are delegated. Both routers + PLAN §4.
- Case generator was a scratch script; cases are plain YAML and edited by hand from now on.

## Tech debt
- Copilot routing is not covered by the evals (`claude plugin eval` is Claude Code only).
- Evals run the `balanced` strategy only.

## DBA
N/A — no data store.
