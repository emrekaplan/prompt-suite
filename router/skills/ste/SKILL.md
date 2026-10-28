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

From now on, the router writes the request it sends to the tier, and the tier's
chat reply, in STE style. Routing does not change.

If the setting is empty or anything else, say "Use `on` or `off`." Don't print
a marker line, so the current setting stays active.

Don't add a routing line to this reply, and don't delegate to a tier agent.
