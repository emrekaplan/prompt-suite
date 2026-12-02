# QA — m4-evals-release

**Date:** 2026-10-28 · Verdict: **Pass**

- Full evals pass all gates (`.10x/reviews/2026-10-28-m4-evals.md`): tier 0.987, tier+effort 0.983, under-routing 0.007.
- Router fix regression check: router-labeled cases 60/60, no delegation.
- Suite integrity: 100 cases (20/27/28/25), unique names, name prefix matches label, `no-delegation` only on router cases, `no-under-route` on all others.
- Both workflows parse as YAML; `validate --strict` passes for marketplace and plugin.
- Release checklist §1 consistency: display tables match `model:` on both hosts; step 5b matches `balanced.md`; manifests both 1.0.0.

## Known gaps (accepted)
- Copilot routing not evaluated (no Copilot eval runner; M3 live check still with the owner).
- Only the `balanced` strategy is evaluated.
- Three runs per case: a 1/3 miss is noise-sensitive; watch `eco-change-constant` (2/3 over-routed).
