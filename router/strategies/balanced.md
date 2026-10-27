# Balanced

## Metadata

- **ID:** balanced
- **Description:** Good quality at moderate cost: Sonnet for normal work, Haiku for simple asks, Opus for hard tasks.
- **Version:** 1

## Objective

Use the mid tier for everyday coding work. Drop to eco for simple, low-risk
requests and move up to smart only for tasks that need deep or broad
reasoning. Trades some cost for reliable quality on normal work.

## Decision rules

1. **When:** Architecture or system design, security review, multi-file refactor, an unclear bug or root-cause hunt, or performance work.
   - **Model tier:** smart
   - **Effort:** medium
   - **Reason:** Needs deep or cross-cutting reasoning that the mid tier may miss.
2. **When:** Writing or changing code in one or two files, writing tests, or reviewing a small diff.
   - **Model tier:** balanced
   - **Effort:** medium
   - **Reason:** Normal, well-scoped coding work.
3. **When:** Explanations, renames, formatting, docs or comment edits, simple single-step edits, or shell one-liners.
   - **Model tier:** eco
   - **Effort:** medium
   - **Reason:** Simple, low-risk task that the cheapest tier handles well.

## Escalation and fallback

- **No clear match:** use **balanced** at **medium** and prefix the reason with `fallback:`.
- **Tier reports `ESCALATE:`:** move one tier up at the same effort (eco → balanced, balanced → smart). Escalate at most once per prompt.
- **Already on smart:** raise effort to **high** instead of changing tier.
- **Ambiguous or unusually high-impact prompt:** prefer the higher of the two plausible tiers. High impact alone does not mean a particular model is safer or more accurate.

## Routing line

End every routed reply with exactly one line stating what was applied:

```text
↳ <strategy> → <tier> · <model> · <effort> · <reason>
```

- `<model>` is the provider model actually used (for example `Sonnet 5.5` or
  `GPT-6.1 Terra`).
- If the host could not apply the rule's effort and the agent's default was
  used instead, write `<effort> (agent default)`.
- Prefix the reason with `escalated:` or `fallback:` when that path was taken.
