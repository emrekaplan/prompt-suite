# ADR-004: STE style on by default; STE-style plugin text; skill on/off

**Status:** Accepted
**Date:** 2026-11-26
**Feature:** ste-default
**Author:** 10x-Team (Architect)
**Amends:** ADR-002 decision 3 (the final fallback changes from off to on)

## Context
- Owner wants STE-style wording to be the normal behavior, not an opt-in.
- Router, skill and strategy text was rewritten in STE style (PR #15) to improve clarity. The saving in tokens was small (about 4%).
- The `route` skill was renamed `prompt-router` and gets an `on|off` argument (PR #18).

## Decision
1. **STE is on by default.** Precedence, highest first: session marker (`/prompt-router:ste on|off`) > plugin option `ste` (`auto|on|off`, default `auto`; Claude Code only) > strategy `## Writing style` `- **STE:** on|off` > **on**.
2. Everything else in ADR-002 stays: routing uses the original prompt, protected text is copied verbatim, chat only, ` · STE` in the routing line, tier agents unchanged.
3. **Plugin text is written in STE style** (routers, skills, strategies). Markers, the routing line format, built-in `balanced` rules and savings formulas stay verbatim because tests and evals parse them.
4. **Skill command:** `/prompt-router:prompt-router [on|off]` sets the marker `Prompt Router skill for this session: on|off`. Default is on. It affects the skill only, not the router when it is the main agent, and not `/prompt-router:off`.

## Alternatives Considered
| Alternative | Pros | Cons | Why Not |
|---|---|---|---|
| Keep default off | No behavior change for existing users | Owner wants STE as normal | Rejected by owner |
| Default on only in strategies | Per-strategy control | Three files to change; custom strategies miss it | One fallback is simpler |
| Make the skill off also stop the router agent | One switch | Router as main agent is a different path; changes `/off` meaning | Out of scope |

## Consequences
### Positive
- Consistent, shorter replies. Savings estimate gains the `s = 0.85` factor.
### Negative
- Every request has a rewrite step by Haiku or Luna at low effort, so meaning drift is possible.
- Routing line always shows ` · STE` unless the user turns it off.
- Users who relied on unchanged prompts must run `/prompt-router:ste off`.
### Risks
- STE shifts routing or alters protected text → mitigated by routing on the original prompt and the verbatim rule; **evals not yet re-run** with the new default.

## Dependencies
- ADR-001 evals as the regression net. ADR-002 (amended). ADR-003 (`s` and `k` factors).
