---
name: ste
description: Turn STE-style writing (short active sentences, one instruction each) on or off for the rest of this session.
argument-hint: "on|off"
disable-model-invocation: true
---

Prompt Router STE command. Requested setting: `$ARGUMENTS`

If the requested setting is `on` or `off`, reply with exactly this as the last
line (use the setting as written, in lower case):

`Prompt Router STE for this session: <on|off>`

From now on, the router writes the request it sends to the tier in STE style.
The tier replies in STE style in chat. Routing does not change.

If the setting is empty or anything else, say "Use `on` or `off`." Do not print
a marker line. The current setting stays active.

Do not add a routing line to this reply. Do not delegate to a tier agent.
