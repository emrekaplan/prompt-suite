# STE-style prompts and replies (design)

**Date:** 2026-10-28 · **Feature slug:** `ste-style` · **Status:** Approved · **Target:** v1.1, after M4

## Goal
Make prompts clearer for the model and replies easier to read, using a short set of
writing rules inspired by ASD-STE100 Simplified Technical English (STE).

This is **STE-style**, not certified STE. We do not ship or follow the licensed
ASD-STE100 dictionary.

## Decision this reverses
`docs/PLAN.md` §1 lists "no prompt rewriting" as a v1 non-goal. This feature reverses
it on purpose, as an opt-in. An ADR records the change.

## Behaviour
When STE is on, the router:
1. Routes on the **original** prompt. STE never changes the tier or effort.
2. Rewrites the request in STE style in the delegation prompt to the tier agent.
3. Tells the tier agent to write its chat reply in STE style.
4. Writes its own trivial answers in STE style.
5. Reuses the rewritten prompt if escalation happens.

STE applies to **chat replies only**. Files the agent writes (docs, comments,
commit messages) keep the project's style.

## Writing rules (single list, kept in the router)
- Use active voice.
- Write one instruction per sentence.
- Keep sentences short: instructions ≤ 20 words, descriptions ≤ 25 words.
- Use simple, common words. Use one term for one thing.
- Use lists for steps.
- **Never change** code, identifiers, file paths, commands, error text, quoted
  text, URLs or numbers. Copy them exactly.
- If a rewrite could change the meaning, keep the original wording.

## Turning it on (precedence, highest first)
1. Session command: `/prompt-router:ste on` or `/prompt-router:ste off`.
2. Plugin option `ste`: `auto` (default), `on`, `off`. `auto` means "use the strategy's setting".
3. Strategy file: optional `## Writing style` section with `- **STE:** on` or `off`.
4. Otherwise: off.

GitHub Copilot has no plugin options (closed manifest schema), so only 1 and 3 apply there.

## Components (Markdown + JSON only)
| File | Change |
|---|---|
| `agents/router.md` | New STE step: resolve precedence; rules section; rewrite + reply instruction in delegation; `STE` marker in routing line |
| `com.github.copilot/agents/router.agent.md` | Same, without the plugin option |
| `skills/ste/SKILL.md` | New. `on`/`off` prints a session marker line, like `off` and `strategy` |
| `.claude-plugin/plugin.json` | New `userConfig.ste` (`auto` default) |
| `docs/STRATEGY_FORMAT.md` | Optional `## Writing style` section after `## Routing line`; routing-line `STE` marker |
| `README.md` | Usage section |
| Tier agents | No change. Rules travel in the delegation prompt |

## Routing line
When STE is on, add ` · STE` before the reason:
`↳ balanced → smart · Opus 5.5 · medium · STE · multi-file refactor`
When STE is off, the line is unchanged.

## Edge cases
- Direct tier skills (`/prompt-router:eco|balanced|smart <task>`) bypass the router: no STE. Documented, not handled.
- `/prompt-router:off` (routing off): the STE setting still applies, because it is independent of routing.
- Prompts that are mostly code or logs: rewrite only the surrounding prose.
- Non-English prompts: rewrite in the same language using the same rules; do not translate.
- Unknown `ste` option value: treat as `auto`.

## Testing (extends the M4 eval suite)
- Same tier and effort with STE on and off for the same prompt.
- Protected text (paths, identifiers, code blocks) present verbatim in the delegation prompt.
- Replies: active voice, sentence-length limits (LLM grader).
- Precedence: session > option > strategy > off.

## Risks
- Haiku at low effort may alter protected text. Mitigation: hard "never change" rule + evals; raise the bar before release.
- Extra tokens for the rewrite. Expected small: the router already writes the delegation prompt.
