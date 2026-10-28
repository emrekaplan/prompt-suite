# DevOps — ste-style

**Date:** 2026-10-28

- CI: `Validate plugin` green on 8dfdd64. Eval workflow unchanged (manual, needs `ANTHROPIC_API_KEY`, not set).
- Release 1.1.0: merge PR #4 to `main`, then tag `v1.1.0` on the merge commit.
- Owner actions: push tag `v1.0.0` on d85cf34 (this session cannot push tags), then `v1.1.0` after the merge.
- Rollback: revert the merge. STE is off by default, so users who don't opt in are unaffected.
