# CTO — token-savings

## Verdict: build, estimate-only, markdown-only (owner chose option A)
- Problem: users can't see what routing buys them. Show "saved ~X% in / ~Y% out" after each reply.
- Plugin has no access to real token counts without code (PLAN §1). So the router estimates; the line says `(est.)`.
- Rejected: B (hook reading real `usage`; breaks markdown-only rule, Claude-only). C (hybrid) deferred as a later add-on.

## Method (see `calculation_details.md`)
- Baseline (owner chose A): Opus 5.5 at medium effort for every prompt.
- Price-weighted: `saved_in = 1 − k·R − 0.025`, `saved_out = 1 − r·f·s`. Levers: tier price ratio `r`, effort `f`, STE prompt `k` and reply `s`, router overhead.
- Reference prices: Anthropic list, Haiku 5.5 0.10/0.50, Sonnet 5.5 2/10, Opus 5.5 4/20 ($/1M). Google not used. Copilot uses the same ratios (assumption).

## Risks and trade-offs accepted
- Effort factors (0.6/1/1.6) and STE reply factor (0.85) are my estimates, low confidence; listed in the assumptions table.
- Low-effort Haiku does the arithmetic; may be off by a few points.
- Router system prompt tokens are not counted; savings on very short prompts are overstated.
- Negative savings are shown, not hidden.
- Two-way door: remove step 7 from both router files.

## Success criteria
- Every non-off reply ends with the segment; existing routing gates unchanged; examples in the doc reproduce by hand.
## Review point
- After a first live run: compare estimates with `/cost` on a handful of prompts; tune `f` and `s`.
