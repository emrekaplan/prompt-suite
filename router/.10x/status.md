# Status

**Date:** 2026-10-28

## Features
| Slug | Phase | Next |
|---|---|---|
| `prompt-router` | Discovery confirmed by owner | — |
| `m4-evals-release` | Phase 6 Delivery complete | Owner merges PR, then tag `v1.0.0` |
| `ste-style` | Phase 0 complete: spec approved | Phase 1 Strategy (v1.1) |

## Milestones (docs/PLAN.md §9)
- [x] M0 skeleton + tier agents
- [x] M1 router on every prompt (18/20)
- [x] M2 strategies + session control
- [~] M3 Copilot: files built; live routing not run
- [x] M4 evals + release (gates pass; tag after merge)
- [ ] v1.1 STE-style

## Blockers
- Copilot live routing needs a run by the owner.
- No `ANTHROPIC_API_KEY` secret (owner decision): evals run locally.

## m4-evals-release tasks
- [x] T1 README + .gitignore
- [x] T2 smoke run: 36/36 after router fix (was eco 4/9)
- [x] T3 100 cases written (20/27/28/25)
- [x] T4 full run: tier 0.987, tier+effort 0.983, under-routing 0.007 ($11.19)
- [x] T5 manual eval workflow
- [x] T6 release checklist + consistency checks
- [x] T7 CHANGELOG, 1.0.0, docs
