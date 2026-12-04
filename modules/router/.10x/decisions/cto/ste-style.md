# CTO — ste-style

## Verdict: build, as opt-in, small
- Problem: long, tangled prompts and replies cost reading time and invite misreads. Short active sentences with one instruction each help both the model and the reader.
- Scope is STE-*style*, not certified ASD-STE100: no licensed dictionary shipped (owner decision).
- Reverses PLAN §1 "no prompt rewriting". Allowed only as opt-in; default stays off. ADR-002 records it.

## Build vs buy
- Nothing to buy. A rules list in the router prompt does the job. No code, hooks or proxies (PLAN §8).

## Risks
- Rewrite may alter meaning or protected text (code, paths, numbers). Mitigation: hard "never change" rule, "if unsure keep original", evals that check verbatim protection.
- Low-effort Haiku router does the rewrite. Mitigation: evals first; if protection fails, narrow STE to the reply instruction only.
- Extra tokens: small, since the router already writes the delegation prompt.

## Gate to ship (v1.1)
- STE on never changes tier or effort (same tier-agreement gates as M4).
- Protected text survives verbatim in the delegation prompt.
