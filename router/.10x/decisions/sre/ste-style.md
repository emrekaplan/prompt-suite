# SRE — ste-style

**Date:** 2026-10-28

- No runtime service. Reliability risk is routing drift.
- Signal: the routing line (` · STE` when on). Check it in transcripts.
- Detect drift by running the eval suite per `evals/README.md` before each release.
- Cost: STE adds one rewrite by the Haiku router per prompt, only when on.
- Open: full regression for 1.1.0 not run.
