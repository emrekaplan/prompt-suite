# Prompt Router strategy format

Each strategy is one Markdown file in `strategies/`. The selected strategy is
read as guidance for each prompt. The router recommends a model tier and
reasoning effort; it does not change either setting automatically.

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
6. `## Recommendation format`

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
   - **Model tier:** `economy`, `balanced`, or `capability`.
   - **Effort:** `low`, `medium`, or `high`.
   - **Reason:** Why that recommendation fits.

Use the first matching rule. If no rule clearly matches, use the fallback
section rather than inventing a model or effort value.

### Escalation and fallback

Describe when to recommend a higher model tier or effort, and what to do when
the prompt is ambiguous, unusually high-impact, or outside the listed rules.
Do not treat high impact alone as a reason to claim that a particular model is
safer or more accurate.

### Recommendation format

Every recommendation must include:

```text
Strategy: <strategy name>
Model recommendation: <provider model if known, otherwise model tier>
Effort recommendation: <low | medium | high | unsupported>
Reason: <brief explanation tied to the matching rule>
```

When the active platform does not expose an effort setting, use
`unsupported` and state that limitation. Do not claim that a recommendation
was applied.

## Adding a strategy

Copy the structure of an existing strategy file, choose a unique ID and
filename, then define its objective and ordered rules. Keep rules
understandable in natural language; strategy files are guidance, not executable
configuration.
