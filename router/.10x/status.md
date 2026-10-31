# Status

**Date:** 2026-10-31

## Features
| Slug | Phase | Next |
|---|---|---|
| `prompt-router` | Discovery confirmed by owner | — |
| `m4-evals-release` | Phase 6 Delivery complete | Owner pushes tag `v1.0.0` on d85cf34 |
| `ste-style` | Phase 6 Delivery complete | Owner merges PR #4, then tags `v1.1.0` |
| `token-savings` | Built (v1.2.0), draft PR open | Owner reviews; run smoke evals and compare with `/cost` |

## Milestones (docs/PLAN.md §9)
- [x] M0 skeleton + tier agents
- [x] M1 router on every prompt (18/20)
- [x] M2 strategies + session control
- [~] M3 Copilot: files built; live routing not run
- [x] M4 evals + release (merged as d85cf34)
- [x] v1.1 STE-style (PR #4, awaiting merge)

## Blockers
- Copilot live routing needs a run by the owner.
- No `ANTHROPIC_API_KEY` secret (owner decision): evals run locally.
- Full 100-case regression for 1.1.0 not run (stopped by owner).

## ste-style tasks
- [x] S1 skill + userConfig
- [x] S2 STRATEGY_FORMAT
- [x] S3 Claude Code router
- [x] S4 Copilot router
- [x] S5 STE evals (20/21; noise re-run 8/8)
- [~] S6 regression: smoke 36/36; full run not done
- [x] S7 docs, CHANGELOG, 1.1.0
