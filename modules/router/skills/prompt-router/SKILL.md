---
name: prompt-router
description: Prompt Router procedure for choosing whether to answer directly or which tier (eco, balanced, smart) and effort handle the request. Use on every user request when Prompt Router is active but the router agent is not the main agent. Run with `on` or `off` to enable or disable it for the session.
argument-hint: "[on|off]"
---

Prompt Router skill command. Requested setting: `$ARGUMENTS`

If the requested setting is `off`, reply with exactly this as the last line:

`Prompt Router skill for this session: off`

From now on, do not run this skill. Answer requests as you normally would.
Do not delegate to a tier agent.

If the requested setting is `on` or empty, reply with exactly this as the last
line:

`Prompt Router skill for this session: on`

Then follow the procedure below for later requests.

If the requested setting is anything else, say "Use `on` or `off`." Do not
print a marker line. The current setting stays active.

For a normal request, find the latest "Prompt Router skill for this session"
line in this conversation. If it says `off`, stop and do nothing. If it says
`on`, or there is none, run the procedure.

## Procedure

Use `${CLAUDE_PLUGIN_ROOT}/agents/router.md`. On GitHub Copilot, that path shows
a `${` placeholder; use `../../com.github.copilot/agents/router.agent.md`
(relative to this file) instead.

If a successful read of the applicable file is still visible in this
conversation, reuse its contents. Otherwise read the file. If you know the file
has changed, read it again. Follow its routing procedure (everything after the
front matter). You are not the main router agent, so do not use its eco fast
path; delegate eco tasks normally.
