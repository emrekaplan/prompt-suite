# Prompt Router — Implementation Plan

A plugin for **Claude Code** and **GitHub Copilot** that routes each prompt to the
cheapest model/effort that can handle it (**eco mode**), or to a model picked by
another user-chosen **strategy**.

---

## 1. Goals / non-goals

**Goals**
- Pick a model tier + effort level per prompt based on a strategy.
- Ship as a native plugin for both hosts from one repo and one shared core.
- Be transparent: always show which tier was picked and why.
- Zero network calls by default (local heuristics only).

**Non-goals (v1)**
- Proxying API traffic or holding API keys.
- Replacing the host's own model picker or billing.
- Rewriting the user's prompt.

---

## 2. Key constraint: how routing can actually happen

Neither host lets a plugin silently swap the *main session's* model per prompt.

| Host | What a plugin can do | What it can't |
|---|---|---|
| Claude Code | `UserPromptSubmit` hook injects `additionalContext` or blocks; subagents and commands accept a `model` field | Hook can't set model/effort or rewrite the prompt (effort is read-only input) |
| Copilot (VS Code / CLI / app) | Custom agents (`*.agent.md`) accept a `model` field; plugins bundle agents, skills, hooks | Per-prompt model switch from a hook — **unverified** |

**So the design routes by delegation:**
1. A prompt hook classifies the prompt and tells the main agent which tier to use.
2. The main agent hands the work to a tier agent (`router-eco`, `router-balanced`,
   `router-power`), each pinned to a model.
3. Users can also bypass auto-routing with explicit commands (`/prompt-router:eco …`).

Trade-off: delegation adds one orchestration step on the main model. For tiny
prompts in eco mode, the hook can instead just tell the main agent to "answer
briefly, no tools" — cheaper than spawning a subagent.

---

## 3. Strategies

| Strategy | Behavior |
|---|---|
| `eco` (default) | Lowest tier that clears the complexity threshold; low effort |
| `balanced` | Mid tier by default; escalate on high complexity |
| `quality` | Top tier, high effort for anything non-trivial |
| `fixed:<tier>` | Always one tier (useful for A/B and debugging) |
| `budget` | `eco` once a daily token/cost estimate passes a user cap |
| `custom` | User rules in `router.config.yaml` (regex/keyword → tier) |

Strategy is set via plugin `userConfig` (Claude: picker in `/config`), env var
`PROMPT_ROUTER_STRATEGY`, or `/prompt-router:strategy <name>` for the session.
Precedence: session command > env var > project config > user config > default.

---

## 4. Architecture

```
prompt ──► host hook ──► core/classify ──► core/policy(strategy) ──► decision
                                                                       │
             host adapter renders decision ◄──────────────────────────┘
             (context text + chosen tier agent + status message)
```

**Core (host-agnostic, pure functions)**
- `classify(prompt, ctx) → { complexity: 0..1, signals[] }`
  - Signals: length, code blocks, "refactor/design/debug/architecture" keywords,
    multi-step language, number of files mentioned, question vs. task.
- `decide(classification, strategy, config) → { tier, effort, reason }`
- `tiers.yaml`: tier → model per host (e.g. eco → `haiku` / Copilot mini model).
  Model IDs live only here, so model upgrades are a config change.

**Adapters**
- `adapters/claude/` — hook entry, agents, skills/commands, `plugin.json`.
- `adapters/copilot/` — Agent Plugins `plugin.json`, `*.agent.md`, hooks.

**Runtime choice:** TypeScript → single bundled JS file, no deps.
- Hook latency matters (runs on every prompt); Node starts fast and ships with
  Copilot CLI. Python is the alternative if the target users lack Node.

---

## 5. Repo layout

```
prompt_router/
├── core/                    # classify, decide, config loader (TS)
│   └── test/                # unit tests + golden prompts
├── config/
│   ├── tiers.yaml
│   └── router.config.example.yaml
├── claude-plugin/
│   ├── .claude-plugin/plugin.json
│   ├── hooks/hooks.json     # UserPromptSubmit → dist/route.js
│   ├── agents/              # router-eco.md, router-balanced.md, router-power.md
│   ├── skills/              # eco, balanced, power, strategy, stats
│   └── dist/route.js
├── copilot-plugin/
│   ├── plugin.json
│   ├── com.github.copilot/  # agents/*.agent.md, hooks
│   └── skills/              # shared skill content where formats match
├── scripts/build.mjs        # bundles core into both plugins
└── docs/PLAN.md
```

---

## 6. Claude Code adapter (details)

- **Hook** `UserPromptSubmit` → `dist/route.js`:
  - Reads prompt + `effort` from stdin JSON.
  - Emits `hookSpecificOutput.additionalContext`, e.g.
    `"[prompt-router] strategy=eco tier=eco reason=short factual question → delegate to prompt-router:router-eco"`.
  - Emits `systemMessage` so the user sees the decision.
  - Must finish in < 100 ms; on any error exit 0 with no output (fail open).
- **Agents**: `router-eco` (`model: haiku`), `router-balanced` (`model: sonnet`),
  `router-power` (`model: opus`).
- **Skills/commands**: `/prompt-router:eco <task>`, `:power`, `:strategy`, `:stats`, `:off`.
- **userConfig**: `strategy` (with `options`), `daily_budget`, `show_decisions`.
- **State**: decisions log as JSONL in `${CLAUDE_PLUGIN_DATA}`.
- **Escape hatch**: a prompt prefix like `!power` or `!noroute` overrides per prompt.

## 7. Copilot adapter (details — verify before building)

- Agent Plugins 1.0 `plugin.json`; agents/hooks under `com.github.copilot/`;
  skills + MCP in standard locations (shared with Claude where possible).
- Tier agents as `router-eco.agent.md` etc. with `model:` frontmatter.
- Prompt hook if the host exposes one with context injection; otherwise rely on
  an always-on instructions file + explicit `/agent router-eco` usage.
- **Spike first (M2 day 1):** confirm hook events, whether hooks can inject
  context, and model names available per Copilot plan.

---

## 8. Milestones

| # | Deliverable | Exit criteria |
|---|---|---|
| M0 | Scaffold, build script, CI (lint, tests, `claude plugin validate --strict`) | CI green on empty plugins |
| M1 | Core classifier + policy, golden set of ~100 labeled prompts | ≥ 85% tier agreement on golden set |
| M2 | Claude adapter: hook, 3 agents, commands, userConfig | Installs via `--plugin-dir`; routes end-to-end |
| M3 | Copilot spike + adapter | Same flows work in VS Code + Copilot CLI |
| M4 | `budget` + `custom` strategies, `/stats` with estimated savings | Stats match log; budget switch tested |
| M5 | Optional LLM classifier (cheap model) behind a flag; marketplace publish | Opt-in only; docs + changelog |

---

## 9. Testing

- **Unit**: classifier signals, policy table per strategy, config precedence.
- **Golden set**: labeled prompts → expected tier; track agreement + "under-routing"
  rate (hard prompt sent to eco) separately — under-routing hurts more than over.
- **Contract**: hook stdin/stdout fixtures for each host.
- **E2E**: Claude plugin evals / headless run with `-p`; manual Copilot checklist.
- **Perf**: hook p95 < 100 ms.

---

## 10. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Eco tier fails a hard task | Escalate on failure signal (agent reports "needs more capability") → next tier; under-routing metric in tests |
| Main model ignores routing hint | Strong, short context wording; measure follow rate in evals |
| Delegation overhead erases savings | Skip delegation for trivial prompts; measure net tokens |
| Host APIs change (model names, hook fields) | All IDs in `tiers.yaml`; contract tests pin hook I/O |
| Copilot hook capability differs | M3 spike before committing to design |
| Privacy | No network, no prompt text in logs by default (log hashes + signals only) |

---

## 11. Open questions

1. Primary runtime: Node (recommended) or Python?
2. Default strategy: `eco` or `balanced`?
3. Should eco also lower effort in Claude (agent-level effort) — confirm support.
4. Which Copilot surfaces are must-have for v1: VS Code, CLI, or both?
