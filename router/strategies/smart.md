# Smart

## Metadata

- **ID:** smart
- **Description:** Best answer quality: Opus for real work, Sonnet only for simple asks.
- **Version:** 1

## Objective

Maximize answer quality. Send all substantive work to the smart tier. Use
balanced only for simple, low-risk requests. Cost is secondary.

## Decision rules

1. **When:** Explanations, renames, formatting, or simple single-step edits.
   - **Model tier:** balanced
   - **Effort:** medium
   - **Reason:** Simple task where the top tier adds cost without better results.
2. **When:** Everything else.
   - **Model tier:** smart
   - **Effort:** medium
   - **Reason:** Quality first for any substantive work.

## Escalation and fallback

- **No clear match:** use **smart** at **medium** and prefix the reason with `fallback:`.
- **Tier reports `ESCALATE:`:** from balanced, move to smart at medium; from smart, raise effort to **high**. Escalate at most once per prompt.
- **Ambiguous or unusually high-impact prompt:** use smart. High impact alone does not make a model safer or more accurate.

## Routing line

End every routed reply with exactly one line:

```text
↳ <strategy> → <tier> · <model> · <effort> · <reason>
```

- `<model>`: the model used, as named in the router's tier table (for example `Sonnet` or `GPT-6.1 Terra`).
- If the host could not apply the effort, write `<effort> (agent default)`.
- Prefix the reason with `escalated:` or `fallback:` when that path was taken.
