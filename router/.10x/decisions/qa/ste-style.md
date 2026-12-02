# QA — ste-style

**Date:** 2026-10-28 · Verdict: **Pass with a known gap**

- STE evals 20/21 (miss was noise, re-run 8/8). Protected text (identifiers, path, number) kept in the delegated prompt.
- Smoke regression, STE off: 36/36.
- Manual checks: strategy-level STE works; session marker overrides it.
- Manifests both 1.1.0. Both routers have the same STE section.
- Details: `.10x/reviews/2026-10-28-ste-style.md`.

## Known gaps (accepted)
- Full 100-case regression with STE off not run (stopped by owner). Run it before relying on 1.1.0 numbers.
- Copilot not evaluated. STE tested only with `balanced`.
