# Architect — m4-evals-release

See **ADR-001**.

## Components
| Unit | Path | Purpose |
|---|---|---|
| Eval cases | `evals/routing/<label>/<case>/case.yaml` | One labeled prompt + graders |
| Eval guide | `evals/README.md` | Run commands, label rules, `jq` metrics, gates |
| Eval workflow | `.github/workflows/evals.yml` | Manual CI run + gate |
| Release docs | `CHANGELOG.md`, `docs/RELEASE.md` | Versions; pre-release checklist (consistency checks) |
| Manifests | `.claude-plugin/plugin.json`, `plugin.json` | Version 1.0.0 |
| Ignore | `.gitignore` | `evals/results/` |

## Data flow
`claude plugin eval .` → per case: fresh session, router main agent → reply with routing line → regex graders → `results/<ts>/aggregate-result.json` → `jq` → three rates → gate.

## Label distribution (~100)
router 20 · eco 27 · balanced 28 · smart 25. Effort: `low` for router, `medium` for all others (every balanced rule is medium).

## Failure modes
- API error run: scores 0, no graders → excluded from `jq` rates (they count runs with graders); reported separately.
- Escalation on empty workspace → counted as miss; tracked by `no-escalation`.
- Cost runaway → `--max-cost-usd` (exit 2, partial).
