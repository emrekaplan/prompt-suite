# ADR-006: Model aliases from one config, token-only savings estimate

**Status:** Accepted
**Date:** 2026-12-04
**Feature:** tiers-config
**Author:** Claude Code, approved by owner
**Supersedes:** ADR-005 decision 1 (pinned model IDs)
**Related:** ADR-003 (estimated token savings)

## Context
- Model names and efforts were hard-coded in about 110 files: tier agents, both router agents, the README, strategy docs and eval patterns. Every model release meant a manual sweep.
- ADR-005 kept pinned IDs because the savings estimate was price-weighted: an alias resolving to a different model would make the ratios wrong.
- The owner chose aliases and asked that savings count tokens only.

## Decision
1. **`router/tiers.json` is the single source** of each tier's Claude model, Copilot model and default effort. `scripts/sync-tiers.js` rewrites every generated spot; `--check` reports drift and a unit test fails on it.
2. **Claude tiers use aliases** (`haiku`, `sonnet`, `opus`). A full `claude-*` ID is still accepted to pin a version. The routing line shows the family (`Sonnet`), or the version for a pinned ID (`Opus 5.5`).
3. **Savings are token counts, not prices.** `in = −100 × T × k`, `out = 100 × (1 − f × s)`. A cheaper model is no longer counted as a saving; measured tokens come from Prompt Telemetry (2.0.0 dropped its cost figures too).
4. Copilot names stay explicit (Copilot has no aliases); they are edited in `tiers.json` only.

## Alternatives Considered
| Alternative | Pros | Cons | Why Not |
|---|---|---|---|
| Keep pinned IDs (ADR-005) | Exact names | Manual sweep per release | Owner preference; sync script removes most of the cost but not the release step |
| Aliases + price table | Keeps cost estimate | Prices go stale as aliases move | Wrong numbers silently |
| `userConfig` substitution into frontmatter | Per-user models | Undocumented for frontmatter | Unverified behaviour |

## Consequences
### Positive
- A new model ships without a plugin release (aliases follow it).
- One file to change a tier's model or effort.
### Negative
- Input savings are usually negative (the router reads the prompt, then the tier reads it again). Shown honestly.
- On some providers (for example Bedrock) an alias may resolve to an older model; the routing line then shows only the family.
- Users can remap aliases with `ANTHROPIC_DEFAULT_*_MODEL`, which affects the whole session.
### Risks
- A new model changes cost or behaviour without a release → telemetry and evals catch it.

## Revisit when
- Claude Code documents per-agent model overrides for plugins.
- Copilot adds model aliases.
