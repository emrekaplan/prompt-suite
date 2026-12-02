# SDE — prompt-router

- Built: M0 (manifest, tier agents, direct tier skills, CI), M1 (router on every prompt), M2 (strategy/off commands, project strategies, fallback notice, escalation), M3 (Copilot agents + manifest).
- Not built: M4 — `evals/` (~100 labeled prompts), CHANGELOG. Marketplace manifest exists (`.claude-plugin/marketplace.json`).
- Known debt: built-in `balanced` copy in `agents/router.md` must be kept in sync with `strategies/balanced.md` (and Copilot router).
