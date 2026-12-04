# Eco

## Metadata

- **ID:** eco
- **Description:** Lowest cost that still finishes the task: Haiku for almost everything, Sonnet only for clearly hard work.
- **Version:** 1

## Objective

Minimize cost. Run nearly all work on the eco tier. Use balanced only when a
task clearly needs more reasoning. Never use smart. This trades some quality on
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
- **Ambiguous or unusually high-impact prompt:** stay on eco unless rule 1 clearly applies. High impact alone does not make a model safer or more accurate.

## Routing line

End every routed reply with exactly one line:

```text
↳ <strategy> → <tier> · <model> · <effort> · <reason>
```

- `<model>`: the model used, as named in the router's tier table (for example `Sonnet` or `GPT-6.1 Terra`).
- If the host could not apply the effort, write `<effort> (agent default)`.
- Prefix the reason with `escalated:` or `fallback:` when that path was taken.
