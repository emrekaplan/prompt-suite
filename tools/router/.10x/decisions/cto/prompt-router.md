# CTO — prompt-router

- Goal: cut cost/latency by routing each prompt to eco / balanced / smart tier via pluggable Markdown strategies.
- Tech stack: Claude Code plugin format (`.claude-plugin/`), Copilot Agent Plugins 1.0 (root `plugin.json`), agents, skills, strategy `.md` files.
- Non-goals v1: no code, no prompt rewriting, no settings edits, no stateful features (cost tracking, budgets, stats).
- Status: M0–M3 delivered; M4 (evals + release) not started.
