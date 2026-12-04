# Prompt Router strategy format

Each strategy is one Markdown file in `strategies/`. The router reuses a
successful strategy read while it remains in the conversation. Reselect the
strategy after changing it or adding a project override to refresh it.
The router picks a tier and effort from the strategy. A straightforward,
read-only eco explanation of at most one file can run directly on the main
router at low effort instead of the selected low or medium effort; its routing
line reports the actual effort. High-effort rules still use a tier agent.

Use plain Markdown headings and lists rather than platform-specific front
matter. This keeps strategy files portable and lets users add strategies
without writing code.

## Required sections

Every strategy file must contain these sections in this order:

1. `# <Strategy name>`
2. `## Metadata`
3. `## Objective`
4. `## Decision rules`
5. `## Escalation and fallback`
6. `## Routing line`

### Metadata

Include these fields as a Markdown list:

- **ID:** A unique, lowercase kebab-case identifier matching the filename
  without `.md` (for example, `eco` for `eco.md`).
- **Description:** One sentence describing the strategy.
- **Version:** An integer starting at `1`.

### Objective

State the strategy's priority and the trade-off it makes. Keep this brief and
specific enough to guide prompt-by-prompt decisions.

### Decision rules

List rules in priority order, from most specific to least specific. Format
each as an ordered-list item with these four nested fields:

1. **When:** The prompt characteristics that activate the rule.
   - **Model tier:** `eco`, `balanced`, or `smart`.
   - **Effort:** `low`, `medium`, or `high`.
   - **Reason:** Why that tier and effort fit.

Use the first matching rule. If no rule clearly matches, use the fallback
section rather than inventing a model or effort value.

### Escalation and fallback

Describe when to move to a higher model tier or effort, and what to do when
the prompt is ambiguous, unusually high-impact, or outside the listed rules.
Do not treat high impact alone as a reason to claim that a particular model is
safer or more accurate.

### Routing line

Every routed reply ends with exactly one line stating what was applied:

```text
↳ <strategy> → <tier> · <model> · <effort> · <reason>
```

Example:

```text
↳ balanced → smart · Opus · medium · multi-file refactor
```

- `<model>` is the tier's model as named in the router's tier table, from
  `tiers.json` (for example `Sonnet` or `GPT-6.1 Terra`). Claude Code tiers use
  model aliases, so only the family is shown.
- If the host could not apply the rule's effort and the agent's default was
  used instead, write `<effort> (agent default)`.
- Prefix the reason with `escalated:` or `fallback:` when that path was taken.
- The router adds an estimated savings segment after the reason (not part of
  the strategy, and not configurable):
  `↳ balanced → eco · Haiku · medium · rename · saved ~-100% in / ~0% out tokens (est.)`.
  See `calculation_details.md`.

## Optional section

### Writing style

Add this after `## Routing line` to set the strategy's default for STE-style
writing (short active sentences, one instruction each):

```markdown
## Writing style

- **STE:** off
```

- Values: `on` or `off`. Without the section, the setting is off.
- A session command (`/prompt-router:ste`) and the `ste` plugin option override it.
- When STE is on, the routing line has ` · STE` before the reason:
  `↳ balanced → smart · Opus · medium · STE · multi-file refactor`

## Adding a strategy

Copy the structure of an existing strategy file, choose a unique ID and
filename, then define its objective and ordered rules. Keep rules
understandable in natural language; strategy files are read by the router, not
executed as configuration.
