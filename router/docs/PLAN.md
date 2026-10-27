# Prompt Router — Implementation Plan

A **markdown-only** plugin for **Claude Code** and **GitHub Copilot** that routes
each prompt to the cheapest model/effort that can handle it (**eco**), or to
whatever another **strategy** says. Strategies are plain `.md` files, so adding
one later means adding one file — no code, no build.

---

## 1. Goals / non-goals

**Goals**
- Pick model tier + effort per prompt, driven by the active strategy.
- 100% markdown: skills, agents, strategy files, manifests. No Node/Python.
- New strategy = drop a `.md` file into `strategies/` (plugin or project).
- Transparent: every routed answer states the tier and why.

**Non-goals (v1)**
- Proxying API traffic, holding API keys, rewriting prompts.
- Stateful features (cost tracking, budget caps, stats) — these need code; see §9.

---

## 2. Building blocks (Claude Code, verified in docs)

| Need | Markdown mechanism |
|---|---|
| Run work on a cheaper/stronger model | Agent `.md` with `model:` (`haiku` / `sonnet` / `opus` / full ID) |
| Lower/raise effort | Agent or skill `effort:` (`low`…`max`) |
| Router logic | Skill `SKILL.md`; Claude auto-loads it when the request matches its `description` |
| Explicit override | Skills are also `/prompt-router:<name>` commands |
| Fork work to a tier | Skill `context: fork` + `agent: <tier agent>` |
| Pick the active strategy | `userConfig.strategy` → substituted into skill text as `${user_config.strategy}` |
| Find strategy files | `${CLAUDE_PLUGIN_ROOT}` substituted into skill text |
| Always-on routing (opt-in) | Settings `"agent": "prompt-router:router"` makes the main thread a router agent |

---

## 3. How routing works

```
user prompt
   │
   ▼
route skill (auto-loaded by description, or /prompt-router:route)
   │ 1. read active strategy: ${user_config.strategy}  (default: eco)
   │ 2. read strategies/<strategy>.md  (project dir first, then plugin)
   │ 3. classify the prompt using that file's rules
   ▼
delegate to tier agent  ──►  tier-eco (haiku, low)
                         ──►  tier-balanced (sonnet, medium)
                         ──►  tier-power (opus, high)
   │
   ▼
answer + one-line footer: "routed: eco → tier-eco (short factual question)"
```

**Two modes**
- **Advisory (default):** the `route` skill is model-invoked. Simple, zero setup,
  but Claude decides when to load it, so not every prompt is routed.
- **Always-on (opt-in):** user sets `"agent": "prompt-router:router"` (or
  `claude --agent prompt-router:router`). The main thread *becomes* a cheap
  dispatcher (e.g. `haiku`) that answers trivial prompts itself and delegates
  the rest. This is the strongest eco setup.

**Escape hatches:** `/prompt-router:eco <task>`, `/prompt-router:power <task>`,
`/prompt-router:off`.

---

## 4. Strategy file format

`strategies/eco.md`:

```markdown
---
name: eco
description: Cheapest tier that can do the job; escalate only when needed.
default-tier: eco
---

## Rules (first match wins)
- Architecture, security review, multi-file refactor, unclear bug → power
- Writing or changing code in one or two files → balanced
- Questions, explanations, renames, formatting, small edits → eco

## Escalation
If the tier agent reports it is stuck or unsure, retry once on the next tier up.
```

Shipped strategies:

| Strategy | Intent |
|---|---|
| `eco` | Cheapest viable tier, low effort |
| `balanced` | `balanced` by default, escalate on hard tasks |
| `quality` | `power` for anything non-trivial |
| `fast` | Lowest latency: eco/low effort, no escalation |
| `fixed-<tier>` | Always one tier (debugging, A/B) |

**Adding a strategy:** copy a file, edit the rules, set `strategy` to its name.
- Plugin-wide: `strategies/<name>.md`
- Per project: `.prompt-router/strategies/<name>.md` (overrides plugin file of same name)

`userConfig.strategy` is a free-text string (no fixed `options` list) so new
strategy names work without editing `plugin.json`.

---

## 5. Repo layout

```
prompt_router/
├── .claude-plugin/plugin.json      # name, userConfig.strategy
├── skills/
│   ├── route/SKILL.md              # auto router (reads strategy, delegates)
│   ├── eco/SKILL.md                # /prompt-router:eco <task>   (context: fork, agent: tier-eco)
│   ├── power/SKILL.md              # /prompt-router:power <task>
│   ├── strategy/SKILL.md           # /prompt-router:strategy [name] — list/switch for this session
│   └── off/SKILL.md                # stop routing for this session
├── agents/
│   ├── router.md                   # opt-in main-thread dispatcher
│   ├── tier-eco.md                 # model: haiku,  effort: low
│   ├── tier-balanced.md            # model: sonnet, effort: medium
│   └── tier-power.md               # model: opus,   effort: high
├── strategies/                     # eco.md, balanced.md, quality.md, fast.md, fixed-*.md
├── copilot/                        # Copilot-specific agents + manifest (see §6)
├── evals/                          # labeled prompts → expected tier
└── docs/PLAN.md
```

Model names live only in the three `tier-*.md` agents — a model upgrade is a
one-line edit.

---

## 6. Copilot (verify in a spike before building)

- Shared: `strategies/*.md` and `skills/*/SKILL.md` bodies (Agent Skills format
  is read by both hosts).
- Copilot-specific: tier agents as `*.agent.md` with Copilot model names, and
  the Copilot Agent Plugins `plugin.json`.
- Claude-only skill fields (`context`, `agent`, `effort`) are expected to be
  ignored by Copilot → on Copilot the router names the tier agent to use
  (`/agent tier-eco`) instead of forking.
- **Spike checklist:** skill auto-loading, `model:` on `.agent.md`, effort
  support, plugin manifest layout, whether `${…}` substitution exists.

---

## 7. Milestones

| # | Deliverable | Exit criteria |
|---|---|---|
| M0 | Manifest, 3 tier agents, `eco`/`power` skills | `claude plugin validate --strict` passes; `/prompt-router:eco` runs on haiku |
| M1 | `route` skill + `eco`/`balanced`/`quality` strategy files | Auto-routing works on 20 hand-picked prompts |
| M2 | Project-level strategies, `strategy`/`off` skills, `router` agent (always-on) | Custom strategy file picked up with no plugin edit |
| M3 | Copilot spike + `copilot/` adapter | Same strategies work in VS Code + Copilot CLI |
| M4 | Evals (~100 labeled prompts), docs, marketplace entry | ≥ 85% tier agreement; low under-routing |

---

## 8. Testing (still no app code)

- `claude plugin validate --strict` in CI (GitHub Actions only runs the CLI).
- Plugin evals in `evals/`: prompt → expected tier; track under-routing
  (hard prompt sent to eco) separately — it hurts more than over-routing.
- Manual checklist for Copilot surfaces.

---

## 9. Trade-offs of markdown-only

| Lost vs. a code hook | Impact | Mitigation |
|---|---|---|
| Guaranteed routing on *every* prompt | Advisory mode can skip prompts | Opt-in `router` main agent |
| Free classification (no LLM tokens) | The main/dispatcher model spends a few tokens classifying | Dispatcher runs on `haiku`; strategy rules kept short |
| State (budget caps, savings stats) | No `budget` strategy, no `/stats` | Optional add-on later; core stays md-only |
| Deterministic decisions | Classification is LLM judgment | Clear first-match rules + evals |

---

## 10. Open questions

1. Default mode: advisory skill only, or ship `router` as the main agent by default?
2. Default strategy: `eco` or `balanced`?
3. Copilot v1 targets: VS Code, CLI, or both?
