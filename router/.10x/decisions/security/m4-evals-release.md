# Security — m4-evals-release

**Date:** 2026-10-28 · Verdict: **Pass, no findings**

- `evals.yml` triggers on `workflow_dispatch` only (no `pull_request_target`), so only users with write access can run it and forks never see the secret.
- `permissions: contents: read`.
- Inputs (`tag`, `max_cost_usd`) reach the shell only through `env`, never `${{ }}` inside `run:` — no script injection.
- Missing `ANTHROPIC_API_KEY` fails fast with a clear error; the owner chose not to add the secret, so evals run locally.
- `--max-cost-usd` caps spend per run.
- `--trust-plugin` runs this repo's own plugin; `--allow-tools Edit Write` applies inside the eval sandbox's temp project.
- Results (`evals/results/`, `*.results.json`) are git-ignored; scan found no key material in results or docs.

## Accepted
- Actions pinned to major tags (`@v4`), matching `validate.yml`; SHA pinning is optional hardening.
