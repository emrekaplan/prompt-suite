# Handoff

**From:** CTO → **To:** owner

token-savings is delivered in draft PR #9 (1.2.0). Decision: `.10x/decisions/cto/token-savings.md`, ADR-003.

Owner actions:
- Review PR #9; run `claude plugin eval . --tag ste` (new `savings-line` case).
- Compare a few estimates with `/cost`; tune effort factors in `calculation_details.md` if needed.

## Handoff History

### Previous

**From:** DevOps + SRE → **To:** owner

ste-style is delivered in PR #4 (1.1.0). Review: `.10x/reviews/2026-10-28-ste-style.md`.

Owner actions:
- Merge PR #4, then tag `v1.1.0` on the merge commit.
- Push tag `v1.0.0` on d85cf34 (this session cannot push tags).
- Optional: run the full eval suite (`evals/README.md`) and record it in PLAN §11. It was stopped here.
