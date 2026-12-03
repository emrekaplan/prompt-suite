---
name: strategy
description: List Prompt Router strategies, or switch the strategy for the rest of this session.
argument-hint: "[strategy-id]"
disable-model-invocation: true
---

Prompt Router strategy command. Requested strategy ID: `$ARGUMENTS`

Strategy files are in two places. If both have the same ID, the project file
wins:

1. `.prompt-router/strategies/*.md` in the current project.
2. `${CLAUDE_PLUGIN_ROOT}/strategies/*.md` (plugin). On GitHub Copilot, this
   path shows a `${` placeholder. Use the plugin's `strategies/` folder
   instead, two levels above this file (`../../strategies/`).

**If the ID is empty:** list every strategy from both places as
`- <id> — <Description from its ## Metadata> (project|plugin)`. Mark the active
one with `(active)`. The active strategy is the latest "Prompt Router strategy
for this session" line in this conversation. If there is none, it is the
configured default (`balanced` on GitHub Copilot). Do not print a marker line.

**If an ID was given:** check that `<id>.md` exists in one of the two places.

- If it exists, reply with exactly this as the last line:
  `Prompt Router strategy for this session: <id>`
- If it does not exist, say "Strategy `<id>` not found." and list the available
  IDs. Do not print a marker line. The current strategy stays active.

Do not add a routing line to this reply. Do not delegate to a tier agent.
Selecting an ID again also refreshes its cached strategy on the next request.
