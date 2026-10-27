---
name: strategy
description: List Prompt Router strategies, or switch the strategy for the rest of this session.
argument-hint: "[strategy-id]"
disable-model-invocation: true
---

Prompt Router strategy command. Requested strategy ID: `$ARGUMENTS`

Strategy files live in two places. A project file overrides a plugin file with
the same ID:

1. `.prompt-router/strategies/*.md` in the current project;
2. `${CLAUDE_PLUGIN_ROOT}/strategies/*.md` (plugin). If that path still shows a
   `${` placeholder (GitHub Copilot), use the plugin's `strategies/` folder,
   two levels above this file (`../../strategies/`).

**If no ID was given** (the requested ID above is empty): list every strategy
from both places as `- <id> — <Description from its ## Metadata> (project|plugin)`.
Mark the active one with `(active)`. The active one is the latest
"Prompt Router strategy for this session" line in this conversation, otherwise
the configured default (`balanced` on GitHub Copilot). Do not end with a marker line.

**If an ID was given:** check that `<id>.md` exists in one of the two places.

- If it exists, reply with exactly this as the last line:
  `Prompt Router strategy for this session: <id>`
- If it doesn't, say "Strategy `<id>` not found." and list the available IDs.
  Don't print a marker line, so the current strategy stays active.

Don't add a routing line to this reply, and don't delegate to a tier agent.
