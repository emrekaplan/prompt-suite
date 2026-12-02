# ADR-003: Estimated token savings in the routing line

**Status:** Accepted
**Date:** 2026-10-31
**Feature:** token-savings

## Context
- Owner wants a per-reply "% saved on input / output" figure.
- PLAN §1 forbids code, hooks and stateful cost tracking, so real token counts are unavailable.

## Decision
1. The router appends ` · saved ~<in>% in / ~<out>% out (est.)` to the routing line (step 7 in both router files).
2. Stateless: computed per reply from tier, effort, STE and prompt size. Nothing is stored. This does not reverse the "no cost tracking" non-goal.
3. Baseline: Opus 5.5 at medium effort. Anthropic list prices.
4. Formulas and assumptions live in `calculation_details.md` (single source).
5. Segment is placed last so existing routing-line graders still match.

## Consequences
- Estimates only; labelled `(est.)`. Real usage: `/cost`.
- Small extra router output per reply.
- A real-count version (hook) stays an option for Claude Code later.
