# Security — ste-style

**Date:** 2026-10-28 · Verdict: **No new risk found**

- No code, scripts or network calls added. Plugin stays Markdown, JSON and YAML.
- New input: the `ste` plugin option (`auto|on|off`) and the session marker. Unknown values are ignored, not executed.
- Prompt-injection: a user message that fakes the marker line only changes style, never tier, tools or permissions. Router tools are unchanged.
- Rewrite risk is meaning drift. Mitigation: protected text copied verbatim; keep the original wording if unsure; routing uses the original prompt.
- CI: no new secrets. Eval workflow is still manual.
