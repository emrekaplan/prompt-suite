# Architect — ste-style

ADR-002. Spec: `.10x/specs/2026-10-28-ste-style-design.md`.

## Components
| Unit | Purpose | Depends on |
|---|---|---|
| Router step "STE" (new, after strategy pick) | Resolve on/off by precedence | session marker, `${user_config.ste}`, strategy `## Writing style` |
| Router "STE rules" section | Single rules list | — |
| Delegation prompt builder (router step 6) | Rewritten request + reply instruction when on | STE state |
| `skills/ste` | Prints `Prompt Router STE for this session: on\|off` | — |
| `userConfig.ste` | `auto` / `on` / `off` | Claude Code only |
| Strategy `## Writing style` (optional) | Per-strategy default | `docs/STRATEGY_FORMAT.md` |

## Data flow
1. Router reads session markers (steps 1) incl. the new STE marker.
2. Picks strategy and tier on the **original** message (steps 2–5 unchanged).
3. Resolves STE: marker > option > strategy section > off.
4. If on: delegation prompt = STE rewrite of prose + protected text verbatim + "Reply in STE style: <rules>".
5. Escalation reuses the same rewritten prompt.
6. Routing line adds ` · STE` before the reason.

## Failure modes
- Unknown option value → `auto`. Unreadable strategy section → off.
- Rewrite unsure → keep original wording. Mostly-code prompt → rewrite only surrounding prose.
- Router `off` (routing off): STE still applies; it is independent.
- Placeholder `${user_config.ste}` unreplaced (`--plugin-dir`, Copilot) → treat as `auto`.
