# DevOps — ste-style

**Date:** 2026-10-28

- CI: `Validate plugin` green on 8dfdd64. Eval workflow unchanged (manual, needs `ANTHROPIC_API_KEY`, not set).
- Release 1.1.0: merge PR #4 to `main`. (Historical: this was then tagged `v1.1.0` by hand. Since the monorepo merge, the suite `Release Prompt Suite` workflow tags and publishes automatically after `validate` passes; no manual tag pushes.)
- Historical owner action: push tag `v1.0.0` on d85cf34. Obsolete.
- Rollback: revert the merge. STE is off by default, so users who don't opt in are unaffected.
