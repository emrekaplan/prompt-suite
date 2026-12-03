# Architect — prompt-router

## Components
| Unit | Path | Role |
|---|---|---|
| Router agent | `agents/router.md`, `com.github.copilot/agents/router.agent.md` | Main-thread agent (Haiku 5.5 / GPT-6 Luna, low). Answers trivia or delegates |
| Tier agents | `agents/tier-{eco,balanced,smart}.md` + Copilot twins | Do the work with full tools at a fixed model |
| Strategies | `strategies/*.md`, `.prompt-router/strategies/*.md` (project override) | First-match decision rules → tier + effort + reason |
| Skills | `skills/{eco,balanced,smart,route,strategy,off}` | Direct tier runs, session strategy switch, off switch |
| Manifests | `.claude-plugin/{plugin,marketplace}.json`, `plugin.json`, `settings.json` | Host wiring; `settings.json` sets router as main agent |

## Data flow
Prompt → router → (session override? → trivial? → load strategy → first-match rule) → `Agent(tier-X, effort)` → answer + one routing line. `ESCALATE:` triggers one re-route.

## Failure modes
- Strategy unreadable → built-in `balanced` rules + one-time notice.
- `--plugin-dir` leaves `${user_config.strategy}` unsubstituted → `balanced`.
- Copilot: no default-agent setting; user must select the router.
- Built-in rules duplicate `strategies/balanced.md` → drift risk (M4 check covers it).
