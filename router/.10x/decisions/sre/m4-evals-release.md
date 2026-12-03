# SRE — m4-evals-release

**Date:** 2026-10-28

- No running service; "reliability" is routing quality. The eval gates act as the SLO: tier ≥ 0.85, tier+effort ≥ 0.80, under-routing ≤ 0.05.
- Signal: re-run the full suite before each release and after any change to `agents/router*`, `strategies/` or tier models. Record results in PLAN §11.
- Cost: ~$11 per full run, ~$1.3 per smoke run on Claude Code 2.1.312.
- Drift risk: model or Claude Code updates can shift routing; the pinned CLI version in `evals.yml` keeps runs comparable.
