# M4 — Evals and release (design)

**Date:** 2026-10-28 · **Feature slug:** `m4-evals-release` · **Status:** Approved (scope from `docs/PLAN.md` §9 M4)

## Goal
Measure routing quality with a repeatable eval suite, then cut the first tagged release.

## Scope
1. **Eval suite** in `evals/`, in the `claude plugin eval` format (`evals/**/case.yaml` or `prompt.md` + `graders/*.md`; Claude Code 2.1.312).
   - About 100 labeled prompts. About 20 are trivial and labeled `router`.
   - Each case has a label: expected tier + expected effort.
   - Graders check the routing line: tier, effort, and format (exactly one line, last line).
2. **Metrics and gates** (from PLAN §9):
   - Tier agreement ≥ 85%.
   - Tier + effort agreement ≥ 80%.
   - Under-routing (sent lower than its label) ≤ 5%, reported separately.
3. **Consistency checks:**
   - Router display table matches the tier agents' `model:` values.
   - Router built-in `balanced` rules match `strategies/balanced.md`.
4. **Release:** `CHANGELOG.md`, version bump in both manifests, marketplace entry checked.

## Out of scope
- Copilot live eval runs (needs the owner's Copilot token; tracked separately).
- STE cases. They come with the STE feature (`2026-10-28-ste-style-design.md`), which extends this suite.

## Constraints
- Markdown, YAML and JSON only. No scripts.
- Evals run on the owner's machine or CI with a credential. Cost: about 100 agent runs per full pass.

## Testing
- `claude plugin validate --strict .` still passes.
- One full eval run recorded in `docs/PLAN.md` §11 and `.10x/reviews/`.
