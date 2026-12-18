# AI PR Gate

A reusable, **inactive** template (nothing here runs in this repo's CI). It is the AI-PR Gate design adapted
to stdlib-only Python projects (no Java, no `uv.lock`). Copy it into a target repo to enable it.

## Install in a target repo

1. Copy this folder's contents to the repo root (`scripts/ci/`, `.ci/`, `.github/`, `AGENTS.md`).
2. The `secrets` check runs PromptSuite's `tools/shield` (`PYTHONPATH=tools/shield`). Vendor `tools/shield/` into the
   target, or replace `scripts/ci/secrets_scan.py` with gitleaks (pin its SHA-256).
3. Replace `@emrekaplan` in `.github/CODEOWNERS`, edit `.ci/secrets-allowed-paths.txt`, and drop the two
   allowlist entries in `.ci/suppressions-allowlist.toml` that fingerprint this template's own files.
4. Open a PR; `scripts/ci/gate.sh all` must pass. Then follow "One-time owner steps" below.

Principle: trust execution evidence, not an agent's description of its own work. Each check writes
`gate-evidence/check-<name>.json`; `ci-gate` merges them into one bundle with a SHA-256 digest and fails if any
expected check is missing, failed, timed out, skipped or cancelled.

## Trust model

CI checks out the base commit's `scripts/ci/` and `.ci/` into `.gate-trusted/` and runs the gate from there. A PR can change code the gate scans, but not the checks or the allowlists that judge it. Locally, `GATE_CI` and `GATE_CONFIG` default to the checkout, so `scripts/ci/gate.sh all` still works on your branch. Changes to the gate itself therefore take effect after they merge to the base branch.

## Run it locally

```bash
scripts/ci/gate.sh all                    # same commands as CI (commit first: only committed changes are diffed)
scripts/ci/gate.sh secrets escape-hatches # individual checks
BASE_SHA=$(git merge-base origin/main HEAD) scripts/ci/gate.sh supply
```

## Checks (`scripts/ci/expected-checks.txt`)

| Check | What it blocks |
|---|---|
| `secrets` | Secret patterns on lines the PR adds (scanned with PromptSuite's own `tools/shield`; PII-only matches ignored; fixture paths in `.ci/secrets-allowed-paths.txt`) |
| `new-deps` | A new direct dependency in any `tools/*/pyproject.toml` not approved in `.ci/approved-dependencies.toml` (typosquat/hallucination guard) |
| `workflow-pins` | Any workflow action not pinned to a 40-char commit SHA |
| `escape-hatches` | New `# noqa`, `# type: ignore`, `# pragma: no cover`, skipped tests, `eval`/`exec`, TLS-off, `eslint-disable`, `it.skip`, `continue-on-error: true` unless fingerprinted in `.ci/suppressions-allowlist.toml` |
| `placeholders` | Unresolved design-doc placeholders (angle-bracket SHA, VERSION, owner) in gate files |
| `gate-selftest` | Unit tests proving every check above fails closed (`scripts/ci/tests`) |

A check with nothing to do still records PASS with `noop=true`; there is no SKIP status.

## Deliberately not included from the design

- Java gates (Maven, Error Prone, NullAway, PIT, Jazzer), basedpyright, mutmut, Hypothesis, Semgrep, OSV, gitleaks:
  this repo has no Java, no lockfiles and no third-party dependencies. The existing per-tool CI already enforces
  98% line / 94% branch coverage. Semgrep is replaced by the stdlib `escape_hatch_audit.py`; gitleaks by `tools/shield`
  (release checksums could not be fetched from this environment, and an unpinned binary would defeat the gate).
- `release.yml` gating: releases here are automatic on merge after `validate`; left untouched.
- Nightly deep run: nothing deep to run yet.

## One-time owner steps (repo settings, not doable from a PR)

1. After a few green runs, add **`ci-gate`** as a required status check next to `validate`
   (`.github/rulesets/main.json` is not changed by this PR).
2. To make `.github/CODEOWNERS` effective, enable **Require review from Code Owners** and
   **Require approval of the most recent push** in a ruleset (see design section 10.2). Agents must act as a
   different GitHub identity than the code owner, or the review requirement protects nothing.
3. Review `.ci/secrets-allowed-paths.txt` and the empty allowlists; they are the only approval path.

## Canary checks (design section 9, phase 5, adapted)

Each canary PR must fail at the listed check: a fake `AKIA...` key (`secrets`), a typo dependency in a
`pyproject.toml` (`new-deps`), `# noqa` or `it.skip` (`escape-hatches`), `uses: actions/checkout@v4` (`workflow-pins`),
removing a name from a `gate.sh` group (`ci-gate`: `MISSING evidence`), editing the workflow (blocked on code-owner review).
Most are covered offline by `gate-selftest`.
