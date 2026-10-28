# DevOps — m4-evals-release

**Date:** 2026-10-28

- CI: `Validate plugin` on every push/PR (unchanged). `Routing evals` is manual and needs `ANTHROPIC_API_KEY` (not set — owner decision); local runs per `evals/README.md` are the default.
- Release: follow `docs/RELEASE.md`. After PR merge, tag `v1.0.0` on the merge commit.
- Rollback: users pin or reinstall the previous version; the marketplace entry serves the default branch, so revert the merge commit if 1.0.0 must be pulled.
