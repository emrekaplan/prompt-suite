# ADR-002: Opt-in STE-style rewriting in the router

**Status:** Accepted
**Date:** 2026-10-28
**Feature:** ste-style
**Author:** 10x-Team (Architect + Staff Engineer)
**Supersedes:** the PLAN §1 non-goal "no prompt rewriting" (for opted-in sessions only)

## Context
- Owner wants prompts and chat replies in a Simplified-Technical-English *style*: active voice, one instruction per sentence, short sentences. Not certified STE.
- v1 promised not to rewrite prompts, so routing stays predictable and the user's words reach the tier unchanged.
- The router already writes the delegation prompt, so it is the natural place to rewrite. Plugin is Markdown + JSON only.
- Copilot manifests allow no plugin options; Claude Code has `userConfig`.

## Decision
1. **Rewrite in the router**, not in a new agent or skill. One rules list lives in each router file.
2. **Route on the original prompt.** STE never changes tier or effort.
3. **Opt-in, default off.** Precedence, highest first: session marker (`Prompt Router STE for this session: on|off`, set by `/prompt-router:ste`) > plugin option `ste` (`auto|on|off`, default `auto`) > strategy `## Writing style` `- **STE:** on|off` > off.
4. **Chat only.** The router tells the tier to reply in STE style; files the agent writes keep project style.
5. **Protected text is copied verbatim:** code, identifiers, paths, commands, error text, quotes, URLs, numbers. If a rewrite could change meaning, keep the original wording.
6. **Visible:** routing line gets ` · STE` before the reason when active.
7. **Tier agents unchanged.** The rules travel in the delegation prompt.

## Alternatives Considered
| Alternative | Pros | Cons | Why Not |
|---|---|---|---|
| Separate `ste` agent that rewrites first | Clean separation | Extra hop, cost and latency; two prompts to keep in sync | Router already writes the delegation prompt |
| STE rules in every tier agent only (reply style, no prompt rewrite) | No router change; zero routing risk | Does not satisfy "rewrite input prompts" | Owner asked for both |
| Always on | Simple | Changes behaviour for every user; reverses a non-goal globally | Opt-in keeps v1 contract |
| Ship licensed ASD-STE100 dictionary | Real STE | Licence; large; not wanted by owner | Style rules suffice |
| Hook / script rewriter | Deterministic | Plugin must stay Markdown + JSON | Violates PLAN §8 |

## Consequences
### Positive
- Opt-in; routing contract unchanged for everyone else. Reuses the existing marker-line pattern (`off`, `strategy`).
- One rules list, one place to evaluate.
### Negative
- Router prompt grows; Haiku at low effort does the rewriting, so meaning drift is possible.
- Direct tier skills bypass STE (documented).
- Copilot has no plugin option.
### Risks
- Protected text altered → mitigated by verbatim-copy rule + evals; fallback: narrow STE to the reply instruction only.
- STE shifts routing → mitigated by routing on the original prompt + eval gate.

## Dependencies
- ADR-001 evals as the regression net. Session-marker mechanism in `agents/router.md` step 1.
