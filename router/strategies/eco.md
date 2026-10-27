# Eco

## Metadata

- **ID:** eco
- **Description:** Lowest cost that still finishes the task: Haiku for almost everything, Sonnet only for clearly hard work.
- **Version:** 1

## Objective

Minimize cost. Run nearly all work on the eco tier and use balanced only when
a task clearly needs more reasoning. Never use smart. Trades some quality on
harder tasks for the lowest cost.

## Decision rules

1. **When:** Architecture or system design, security review, or a large multi-file refactor.
   - **Model tier:** balanced
   - **Effort:** medium
   - **Reason:** Clearly hard task where the eco tier is likely to fail.
2. **When:** Everything else that needs tools or files.
   - **Model tier:** eco
   - **Effort:** medium
   - **Reason:** Cheapest tier that can complete normal work.

## Escalation and fallback

- **No clear match:** use **eco** at **medium** and prefix the reason with `fallback:`.
- **Tier reports `ESCALATE:`:** move eco → balanced at medium. Escalate at most once per prompt and never beyond balanced.
- **Ambiguous or unusually high-impact prompt:** stay on eco unless rule 1 clearly applies. High impact alone does not mean a particular model is safer or more accurate.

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
