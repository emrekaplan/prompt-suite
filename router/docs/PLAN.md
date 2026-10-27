# Prompt Router — Implementation Plan

A **markdown-only** plugin for **Claude Code** and **GitHub Copilot** (VS Code +
Copilot CLI). A cheap **router** sees every prompt, answers trivial questions
itself, and hands everything else to a model tier chosen by the active
**strategy** (default **balanced**). Strategies are plain `.md` files, so adding
one later means adding one file — no code, no build.

---

## 1. Goals / non-goals

**Goals**
- Route every prompt to a model tier + effort, driven by the active strategy.
- 100% markdown: skills, agents, strategy files, manifests. No Node/Python.
- New strategy = drop a `.md` file into `strategies/` (plugin or project).
- Transparent: every routed answer states the tier and why.

**Non-goals (v1)**
- Proxying API traffic, holding API keys, rewriting prompts.
- Stateful features (cost tracking, budget caps, stats) — these need code; see §10.

---

## 2. Decisions (agreed)

| Topic | Decision |
|---|---|
| Routing mode | **Every prompt** — `router` runs as the main-thread agent by default |
| Trivial questions | **Router answers them itself**, no hand-off |
| Router model | **Always Haiku 5.5, effort `low`**, whatever the strategy |
| Default strategy | **balanced** |
| Copilot targets | **VS Code and Copilot CLI** |

### Model tiers

| Tier | Claude Code | Effort | Copilot | Copilot effort |
|---|---|---|---|---|
| `router` | Haiku 5.5 (`claude-haiku-5-5`) | low | GPT-6 Luna | low |
| `eco` | Haiku 5.5 (`claude-haiku-5-5`) | medium | GPT-6 Luna | medium |
| `balanced` | Sonnet 5.5 (`claude-sonnet-5-5`) | medium | GPT-6.1 Terra | medium |
| `smart` | Opus 5.5 (`claude-opus-5-5`) | medium | GPT-6.1 Sol | medium |

Copilot model names are written exactly as shown (`model: GPT-6 Luna`,
`model: GPT-6.1 Terra`, `model: GPT-6.1 Sol`). Effort uses the same `effort:`
frontmatter field on both hosts. GPT-6 Luna and GPT-6.1 Terra support effort
low / medium / high; GPT-6.1 Sol's levels are to be confirmed in M3.

Example tier agents:

```yaml
# agents/tier-eco.md (Claude Code)
---
name: tier-eco
model: claude-haiku-5-5
effort: medium
---
```

```yaml
# copilot/agents/tier-eco.agent.md (Copilot)
---
name: tier-eco
model: GPT-6 Luna
effort: medium
---
```

---

## 3. Building blocks (Claude Code, verified in docs)

| Need | Markdown mechanism |
|---|---|
| Run work on a given model | Agent `.md` with `model:` (alias or full ID) |
| Set effort | Agent or skill `effort:` (`low`…`max`) |
| Every-prompt routing | Plugin `settings.json` `{"agent": "prompt-router:router"}` makes the main thread the router while the plugin is enabled |
| Shared routing rules | Skill `SKILL.md`, preloaded into the router via agent `skills:` |
| Explicit override | Skills are also `/prompt-router:<name>` commands |
| Fork work to a tier | Skill `context: fork` + `agent: <tier agent>` |
| Active strategy | `userConfig.strategy` → `${user_config.strategy}` in skill text |
| Find strategy files | `${CLAUDE_PLUGIN_ROOT}` in skill text |

---

## 4. How routing works

```
user prompt
   │
   ▼
router agent — main thread, every prompt (Haiku 5.5, low)
   │ trivial question? ──yes──► answer directly
   │ no
   │ 1. read active strategy: ${user_config.strategy}  (default: balanced)
   │ 2. read strategies/<strategy>.md  (project dir first, then plugin)
   │ 3. classify the prompt with that file's rules
   ▼
delegate to tier agent  ──►  tier-eco      (Haiku 5.5,  medium)
                         ──►  tier-balanced (Sonnet 5.5, medium)
                         ──►  tier-smart    (Opus 5.5,   medium)
   │
   ▼
answer + one-line footer: "routed: balanced → tier-balanced (single-file code change)"
```

**What counts as trivial (router answers itself):** greetings, short factual or
definitional questions, "what does this flag do", clarifying a previous answer —
anything needing **no tools and no file reads**. Anything that touches files,
runs commands or needs multi-step reasoning is delegated.

**Notes**
- The router agent's prompt **replaces** the default Claude Code system prompt
  (CLAUDE.md still loads). So the router stays a thin dispatcher with read-only
  or no tools; all real work happens in tier agents, which keep full tools.
- Routing rules live in the `route` skill, preloaded into the router, so there
  is one source of truth.
- **Opt-out:** `claude --agent <other>` for one session; `/prompt-router:off`
  sends everything to `tier-balanced`; disabling the plugin removes it.

**Escape hatches:** `/prompt-router:eco <task>`, `/prompt-router:balanced <task>`,
`/prompt-router:smart <task>`, `/prompt-router:off`.

---

## 5. Strategies

Default strategies shipped:

| Strategy | Intent | Typical routing |
|---|---|---|
| `balanced` (**default**) | Sensible middle ground | trivial → router · small/simple → eco · normal coding → balanced · hard → smart |
| `eco` | Cheapest viable | trivial → router · most work → eco · only clearly hard → balanced |
| `smart` | Best answer | trivial → router · simple → balanced · everything else → smart |

The router itself is not a strategy: it is always Haiku 5.5 low under every
strategy.

### Strategy file format

`strategies/balanced.md`:

```markdown
---
name: balanced
description: Sonnet for normal work; Haiku for simple asks; Opus for hard tasks.
default-tier: balanced
---

## Rules (first match wins)
- Architecture, security review, multi-file refactor, unclear bug → smart
- Writing or changing code in one or two files → balanced
- Explanations, renames, formatting, small single-step edits → eco

## Escalation
If the tier agent reports it is stuck or unsure, retry once on the next tier up.
```

**Adding a strategy:** copy a file, edit the rules, set `strategy` to its name.
- Plugin-wide: `strategies/<name>.md`
- Per project: `.prompt-router/strategies/<name>.md` (overrides same name in plugin)

`userConfig.strategy` is a free-text string (default `balanced`, no fixed
`options` list) so new strategy names work without editing `plugin.json`.

---

## 6. Repo layout

```
prompt_router/
├── .claude-plugin/plugin.json      # name, userConfig.strategy (default "balanced")
├── settings.json                   # {"agent": "prompt-router:router"} → every prompt routed
├── skills/
│   ├── route/SKILL.md              # routing rules (preloaded into router; fallback auto-skill)
│   ├── eco/SKILL.md                # /prompt-router:eco <task>      (context: fork, agent: tier-eco)
│   ├── balanced/SKILL.md           # /prompt-router:balanced <task>
│   ├── smart/SKILL.md              # /prompt-router:smart <task>
│   ├── strategy/SKILL.md           # /prompt-router:strategy [name] — list/switch for this session
│   └── off/SKILL.md                # stop routing for this session
├── agents/
│   ├── router.md                   # model: claude-haiku-5-5,  effort: low
│   ├── tier-eco.md                 # model: claude-haiku-5-5,  effort: medium
│   ├── tier-balanced.md            # model: claude-sonnet-5-5, effort: medium
│   └── tier-smart.md               # model: claude-opus-5-5,   effort: medium
├── strategies/                     # balanced.md, eco.md, smart.md
├── copilot/                        # Copilot agents (GPT-6 Luna / GPT-6.1 Terra / GPT-6.1 Sol) + manifest
├── evals/                          # labeled prompts → expected tier
└── docs/PLAN.md
```

Model IDs live only in the agent files (pinned full IDs, not aliases, so an
alias change can't silently move a tier) — a model upgrade is a one-line edit.

---

## 7. Copilot — VS Code + Copilot CLI (verify in a spike before building)

- **Shared:** `strategies/*.md` and `skills/*/SKILL.md` bodies (Agent Skills
  format is read by both hosts).
- **Copilot agents** (`*.agent.md`), model names written as-is:
  `router` → `GPT-6 Luna` low; `tier-eco` → `GPT-6 Luna` medium;
  `tier-balanced` → `GPT-6.1 Terra` medium; `tier-smart` → `GPT-6.1 Sol` medium.
- **Every-prompt routing:** no known equivalent of Claude's plugin `agent`
  setting. Candidates: a `router` custom agent selected as default, and/or an
  always-loaded instructions file (`.github/copilot-instructions.md`). Pick
  whichever behaves the same in VS Code and the CLI.
- `effort:` is shared with Claude Code. Claude-only skill fields (`context`,
  `agent`) are expected to be ignored by Copilot → the router names the tier agent to use instead of forking.
- **Spike checklist (VS Code and CLI):** default/always-on agent, skill
  auto-loading, that `model: GPT-6.1 Sol` etc. resolve as written, GPT-6.1 Sol
  effort levels, plugin manifest layout, `${…}` substitution.

---

## 8. Milestones

| # | Deliverable | Exit criteria |
|---|---|---|
| M0 | Manifest, 3 tier agents, `eco`/`balanced`/`smart` skills | `claude plugin validate --strict` passes; each skill runs on its tier's model and effort |
| M1 | `router` agent + plugin `settings.json` + 3 strategy files | Every prompt routed; trivial prompts answered by router; 20 hand-picked prompts land on the expected tier |
| M2 | Project-level strategies, `strategy`/`off` skills, `route` fallback | Custom strategy file picked up with no plugin edit |
| M3 | Copilot spike + `copilot/` adapter | Strategies route every prompt in VS Code **and** Copilot CLI on Luna/Terra/Sol |
| M4 | Evals (~100 labeled prompts), docs, marketplace entry | ≥ 85% tier agreement; low under-routing |

---

## 9. Testing (still no app code)

- `claude plugin validate --strict` in CI (GitHub Actions only runs the CLI).
- Plugin evals in `evals/`: prompt → expected tier (incl. `router` for trivial);
  track under-routing (hard prompt sent too low) separately — it hurts more than
  over-routing.
- Manual checklist for both Copilot surfaces.

---

## 10. Trade-offs of markdown-only

| Lost vs. a code hook | Impact | Mitigation |
|---|---|---|
| Guaranteed routing on every prompt | Needs the router as main agent | Shipped as default via plugin `settings.json` |
| Free classification (no LLM tokens) | Router spends a few tokens per prompt | Router on Haiku 5.5 low; short rules |
| Default Claude Code system prompt on main thread | Router's own prompt replaces it | Router only answers trivia / dispatches; tiers do the work |
| Router answering trivia on Haiku low | Occasional weak answer to a "simple" question | Strict trivial definition (no tools, no files); user can re-ask via `/prompt-router:balanced` |
| State (budget caps, savings stats) | No `budget` strategy, no `/stats` | Optional add-on later; core stays md-only |
| Deterministic decisions | Classification is LLM judgment | Clear first-match rules + evals |

---

## 11. Open questions

1. GPT-6.1 Sol's supported effort levels — confirm in M3 (plan assumes `medium`).
