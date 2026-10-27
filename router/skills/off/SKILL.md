---
name: off
description: Turn Prompt Router classification off for the rest of this session; everything goes to the balanced tier.
disable-model-invocation: true
---

Prompt Router off command. Reply with exactly this as the last line:

`Prompt Router is off for this session`

From now on, every request goes to the balanced tier at its default effort.
Run `/prompt-router:strategy <id>` to turn routing back on.

Don't add a routing line to this reply, and don't delegate to a tier agent.
