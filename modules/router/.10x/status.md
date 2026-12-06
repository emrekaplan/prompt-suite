# Status

**Date:** 2026-12-06

**Layout:** the router is the `modules/router/` folder of the `emrekaplan/prompt-suite` monorepo. Paths below are relative to `modules/router/` unless they start with `.github/` or name the suite root. PR numbers up to #18 are from the old `prompt_router` repository.

**Releases:** the router no longer has its own tags or `Release` workflow. Every merge to `main` that passes `validate` publishes one suite release, tagged `v<version>` from the root `VERSION` (see "Releases" in the root `README.md`).

## Features
| Slug | Phase | Next |
|---|---|---|
| `prompt-router` | Discovery confirmed by owner | — |
| `m4-evals-release` | Phase 6 Delivery complete | Released as router 1.0.0 in the old repository (tag `v1.0.0` there) |
| `ste-style` | Phase 6 Delivery complete | Released as router 1.1.0 in the old repository (tag `v1.1.0` there) |
| `token-savings` | Delivered (router 1.2.0); reworked to token-only by ADR-006 | Optional: compare estimates with `prompt_telemetry routing` |
| `ste-default` | Merged (old PR #18); router 1.4.0 | Shipped in Prompt Suite 1.0.0 with router 1.5.x; no separate router release |
| `router-design-review` | Decided (ADR-005) | None: pinned model IDs, savings estimate kept, layout unchanged |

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

## ste-default tasks (ADR-004)
- [x] D1 STE-style rewrite of routers, skills, strategies (PR #15)
- [x] D2 Runtime-only `Release` workflow, README, CHANGELOG (PR #16)
- [x] D3 Version 1.3.0 and tag `v1.3.0` (PR #17)
- [x] D4 Rename `route` skill to `prompt-router` with `on|off` (PR #18)
- [x] D5 STE on by default; docs, plugin option text, ADR-004 (PR #18)
- [x] D6 Unit tests 34/34
- [~] D7 Smoke and `router` evals ran on PR #18; results in PR comment. Full suite and `ste` tag not run.
- [x] D8 Superseded: the `v1.3.0` release run never published; router changes now ship in the suite release
- [x] D9 Superseded: the router `Release` workflow was replaced by the suite `.github/workflows/release.yml`, called by `ci.yml`
- [x] D10 STE eval `default-on-eco-rename` added (no marker, expects ` · STE · `); not run
- [ ] D11 Test `/prompt-router:prompt-router off|on` in a live session
- [x] D12 PR #18 merged; v1.4.0 release prep started
- [ ] D13 Update `docs/PLAN.md` §1 non-goal and `calculation_details.md` examples that assume STE off

## Release asset preparation (v1.4.0, superseded by the suite release)
- [x] P1 Split install archives by host: Claude Code and GitHub Copilot.
- [x] P2 Limit each archive to its host manifest/agents, shared skills/strategies and referenced calculation details.
- [x] P3 Document archive installation and bump both manifests/changelog to 1.4.0.
- [x] P4 Superseded: there are no `router-v*` tags. Both host archives (`prompt-router-claude-<version>/`, `prompt-router-copilot-<version>/`) ship inside `prompt-suite-<version>.zip` from the automatic suite release.
