# Prompt Router — Implementation Plan

A **markdown-only** plugin for **Claude Code** and **GitHub Copilot** that routes
each prompt to a model tier + effort chosen by the active **strategy**
(default **balanced**; **eco** for cheapest). Strategies are plain `.md` files, so adding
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

## 2. Decisions (agreed)

| Topic | Decision |
|---|---|
| Routing mode | **Every prompt by default** — `router` runs as the main-thread agent |
| Default strategy | **balanced** |
| Eco tier | **Haiku 5.5, effort `medium`** (not low) |
| Copilot targets | **VS Code and Copilot CLI** |

---

## 3. Building blocks (Claude Code, verified in docs)

| Need | Markdown mechanism |
|---|---|
| Run work on a cheaper/stronger model | Agent `.md` with `model:` (`haiku` / `sonnet` / `opus` / full ID) |
| Lower/raise effort | Agent or skill `effort:` (`low`…`max`) |
| Router logic | Skill `SKILL.md`; Claude auto-loads it when the request matches its `description` |
| Explicit override | Skills are also `/prompt-router:<name>` commands |
| Fork work to a tier | Skill `context: fork` + `agent: <tier agent>` |
| Pick the active strategy | `userConfig.strategy` → substituted into skill text as `${user_config.strategy}` |
| Find strategy files | `${CLAUDE_PLUGIN_ROOT}` substituted into skill text |
| Always-on routing (default) | Plugin `settings.json` `{"agent": "prompt-router:router"}` makes the main thread the router agent while the plugin is enabled |

---

## 4. How routing works

```
user prompt
   │
   ▼
router agent (main thread, every prompt)
   │ 1. read active strategy: ${user_config.strategy}  (default: balanced)
   │ 2. read strategies/<strategy>.md  (project dir first, then plugin)
   │ 3. classify the prompt using that file's rules
   ▼
delegate to tier agent  ──►  tier-eco      (claude-haiku-5-5,  medium)
                         ──►  tier-balanced (claude-sonnet-5-5, medium)
                         ──►  tier-power    (claude-opus-5-5,   high)
   │
   ▼
answer + one-line footer: "routed: eco → tier-eco (short factual question)"
```

**Always-on (default):** the plugin's `settings.json` sets
`"agent": "prompt-router:router"`, so the main thread *is* the router on every
prompt. The router runs on `claude-haiku-5-5` (effort `medium`): it answers
trivial prompts itself and delegates everything else to a tier agent.

- The router agent's prompt **replaces** the default Claude Code system prompt
  (CLAUDE.md still loads). So the router stays a thin dispatcher; real work —
  editing, running tools — happens in tier agents, which keep full tools.
- The router keeps the `route` skill's logic in its body (preloaded via the
  agent `skills:` field), so there is one source of routing rules.
- **Opt-out:** `claude --agent <other>` overrides the setting for one session;
  `/prompt-router:off` tells the router to pass everything to `tier-balanced`;
  disabling the plugin removes it entirely.
- **Advisory fallback:** with the router agent off, the `route` skill still
  auto-loads when Claude judges it relevant.

**Escape hatches:** `/prompt-router:eco <task>`, `/prompt-router:power <task>`,
`/prompt-router:off`.

---

## 5. Strategy file format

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
| `balanced` (**default**) | `balanced` tier by default; `eco` for trivial asks, `power` for hard tasks |
| `eco` | Cheapest viable tier (Haiku 5.5, medium effort) |
| `quality` | `power` for anything non-trivial |
| `fast` | Lowest latency: eco tier, no escalation |
| `fixed-<tier>` | Always one tier (debugging, A/B) |

**Adding a strategy:** copy a file, edit the rules, set `strategy` to its name.
- Plugin-wide: `strategies/<name>.md`
- Per project: `.prompt-router/strategies/<name>.md` (overrides plugin file of same name)

`userConfig.strategy` is a free-text string (no fixed `options` list) so new
strategy names work without editing `plugin.json`.

---

## 6. Repo layout

```
prompt_router/
├── .claude-plugin/plugin.json      # name, userConfig.strategy (default "balanced")
├── settings.json                   # {"agent": "prompt-router:router"} → every prompt routed
├── skills/
│   ├── route/SKILL.md              # auto router (reads strategy, delegates)
│   ├── eco/SKILL.md                # /prompt-router:eco <task>   (context: fork, agent: tier-eco)
│   ├── power/SKILL.md              # /prompt-router:power <task>
│   ├── strategy/SKILL.md           # /prompt-router:strategy [name] — list/switch for this session
│   └── off/SKILL.md                # stop routing for this session
├── agents/
│   ├── router.md                   # main-thread dispatcher: claude-haiku-5-5, medium
│   ├── tier-eco.md                 # model: claude-haiku-5-5,  effort: medium
│   ├── tier-balanced.md            # model: claude-sonnet-5-5, effort: medium
│   └── tier-power.md               # model: claude-opus-5-5,   effort: high
├── strategies/                     # eco.md, balanced.md, quality.md, fast.md, fixed-*.md
├── copilot/                        # Copilot-specific agents + manifest (see §6)
├── evals/                          # labeled prompts → expected tier
└── docs/PLAN.md
```

Model IDs live only in the `router.md` and `tier-*.md` agents (pinned full IDs,
not aliases, so an alias change can't silently move a tier) — a model upgrade is
a one-line edit per tier.

---

## 7. Copilot — VS Code + Copilot CLI (verify in a spike before building)

- Shared: `strategies/*.md` and `skills/*/SKILL.md` bodies (Agent Skills format
  is read by both hosts).
- Copilot-specific: tier agents as `*.agent.md` with Copilot model names, and
  the Copilot Agent Plugins `plugin.json`.
- Every-prompt routing on Copilot: no known equivalent of Claude's plugin
  `agent` setting. Candidates to test: a `router` custom agent the user selects
  as default, and/or an always-loaded instructions file
  (`.github/copilot-instructions.md`) telling Copilot to apply the strategy
  first. Pick whichever behaves the same in both VS Code and the CLI.
- Claude-only skill fields (`context`, `agent`, `effort`) are expected to be
  ignored by Copilot → on Copilot the router names the tier agent to use
  (`/agent tier-eco`) instead of forking.
- **Spike checklist (both VS Code and CLI):** default/always-on agent,
  skill auto-loading, `model:` on `.agent.md` (Haiku 5.5 / Sonnet / Opus
  availability per Copilot plan), effort support, plugin manifest layout,
  whether `${…}` substitution exists.

---

## 8. Milestones

| # | Deliverable | Exit criteria |
|---|---|---|
| M0 | Manifest, 3 tier agents, `eco`/`power` skills | `claude plugin validate --strict` passes; `/prompt-router:eco` runs on Haiku 5.5 at medium effort |
| M1 | `router` agent + plugin `settings.json` + `balanced`/`eco`/`quality` strategies | Every prompt routed; 20 hand-picked prompts land on the expected tier |
| M2 | Project-level strategies, `strategy`/`off` skills, `route` skill fallback | Custom strategy file picked up with no plugin edit |
| M3 | Copilot spike + `copilot/` adapter | Same strategies route every prompt in VS Code **and** Copilot CLI |
| M4 | Evals (~100 labeled prompts), docs, marketplace entry | ≥ 85% tier agreement; low under-routing |

---

## 9. Testing (still no app code)

- `claude plugin validate --strict` in CI (GitHub Actions only runs the CLI).
- Plugin evals in `evals/`: prompt → expected tier; track under-routing
  (hard prompt sent to eco) separately — it hurts more than over-routing.
- Manual checklist for Copilot surfaces.

---

## 10. Trade-offs of markdown-only

| Lost vs. a code hook | Impact | Mitigation |
|---|---|---|
| Guaranteed routing on *every* prompt | Needs the router as main agent | Shipped as default via plugin `settings.json` |
| Free classification (no LLM tokens) | Router spends a few tokens per prompt | Router runs on Haiku 5.5; strategy rules kept short |
| Default Claude Code system prompt on main thread | Router's own prompt replaces it | Router only dispatches; tier agents do the work |
| State (budget caps, savings stats) | No `budget` strategy, no `/stats` | Optional add-on later; core stays md-only |
| Deterministic decisions | Classification is LLM judgment | Clear first-match rules + evals |

---

## 11. Open questions

1. Should the router answer trivial prompts itself, or always delegate (simpler, ~1 extra hop)?
2. Does Haiku 5.5 accept every effort level we use? (Docs: "available levels depend on the model" — confirm in M0.)
