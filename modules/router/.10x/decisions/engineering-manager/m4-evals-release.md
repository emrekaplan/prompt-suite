# EM — m4-evals-release

## Tasks (in order)
| # | Task | Est. | Depends |
|---|---|---|---|
| T1 | `.gitignore`, `evals/README.md` (run, labels, `jq` metrics, gates) | 0.5 h | — |
| T2 | 12 `smoke` cases (3 per label); run; calibrate graders and prompt style | 1 h | T1 |
| T3 | Remaining ~88 cases (to 20/27/28/25) | 2 h | T2 |
| T4 | Full run (3 runs/case); compute metrics; fix routing misses in strategy only if a rule is clearly wrong | 1–2 h | T3 |
| T5 | `.github/workflows/evals.yml` (manual) | 0.5 h | T1 |
| T6 | `docs/RELEASE.md` checklist; run consistency checks | 0.5 h | — |
| T7 | `CHANGELOG.md`, bump to 1.0.0, README + PLAN §9/§11 updates | 0.5 h | T4, T6 |

## Risks
- Gates fail on first full run → time-box strategy tuning to 1 h; report numbers honestly rather than relabel to pass.
- Run cost: smoke ≈ $1, full ≈ $10–25. Use `--max-cost-usd 40`.
- Rate limits: `-j 4`.

## Owner input needed
- Version: 1.0.0 proposed. Owner can veto at PR review.
- Add `ANTHROPIC_API_KEY` repo secret to use the CI workflow.
