# Prompt Router — Final Plan & Agent Brief

> **For the implementing agent.** This document is self-contained: every decision
> is final unless marked **VERIFY**. Build milestone by milestone (§9), run each
> milestone's checks before moving on, and stop and report if a **VERIFY** item
> turns out false. Do not add code (no Node, Python, shell scripts) — the plugin
> is markdown + JSON only.

---

## 1. What we are building

**Prompt Router** is a plugin for **Claude Code** and **GitHub Copilot**
(VS Code + Copilot CLI). On every prompt, a cheap **router** agent either answers
a trivial question itself or hands the work to a **tier agent** (eco / balanced /
smart) chosen by the active **strategy**. Each tier pins a model and an effort
level. Strategies are plain `.md` files, so new ones can be added later without
touching anything else.

### Non-goals (v1)
- No code of any kind; no hooks that run scripts.
- No API proxying, API keys, or prompt rewriting.
- No stateful features (cost tracking, budgets, stats).

---

## 2. Final decisions

| Topic | Decision |
|---|---|
| Format | Markdown + JSON only (skills, agents, strategy files, manifests) |
| Routing | **Every prompt**, via the `router` agent as the main-thread agent |
| Trivial prompts | Router answers them itself |
| Router model | Always the cheapest model at `low` effort, under every strategy |
| Default strategy | `balanced` |
| Shipped strategies | `balanced`, `eco`, `smart` |
| Hosts | Claude Code; Copilot in VS Code **and** Copilot CLI |
| Model + effort fields | `model:` and `effort:` in agent frontmatter — **same field names on both hosts** |
| Copilot model names | Written exactly as given, e.g. `model: GPT-6.1 Sol` |

### Tier table (source of truth)

| Agent | Claude Code `model:` | Claude `effort:` | Copilot `model:` | Copilot `effort:` |
|---|---|---|---|---|
| `router` | `claude-haiku-5-5` | `low` | `GPT-6 Luna` | `low` |
| `tier-eco` | `claude-haiku-5-5` | `medium` | `GPT-6 Luna` | `medium` |
| `tier-balanced` | `claude-sonnet-5-5` | `medium` | `GPT-6.1 Terra` | `medium` |
| `tier-smart` | `claude-opus-5-5` | `medium` | `GPT-6.1 Sol` | `medium` |

- Use the full Claude model IDs above, not aliases (`haiku`, `sonnet`, `opus`),
  so a change to an alias can't silently move a tier.
- Model IDs appear **only** in agent files. Nowhere else.
- GPT-6 Luna and GPT-6.1 Terra support effort `low` / `medium` / `high`.
  **VERIFY:** GPT-6.1 Sol supports `medium`.

---

## 3. Platform facts this design relies on

Claude Code (checked against code.claude.com docs):

| Fact | Used for |
|---|---|
| Plugin manifest at `.claude-plugin/plugin.json`; components at plugin root | Layout |
| Plugin root `settings.json` may set `"agent"` (only `agent` and `subagentStatusLine` take effect) | Router on every prompt |
| A main-thread agent takes that agent's model and tools; its prompt **replaces** the default system prompt (CLAUDE.md still loads) | Router design |
| Plugin components are namespaced: agent `router` → `prompt-router:router` | References |
| Agent frontmatter: `name`, `description`, `model`, `effort`, `tools`, `skills`, … | Tier agents |
| Skill frontmatter: `description`, `model`, `effort`, `context: fork`, `agent`, `disable-model-invocation`, `user-invocable`, `argument-hint`, … | Commands |
| `${user_config.KEY}` and `${CLAUDE_PLUGIN_ROOT}` are substituted in skill and agent bodies | Strategy lookup |
| `userConfig` fields need `type`, `title`, `description`; optional `default` | Strategy setting |
| Plugin subagents ignore `permissionMode`, `hooks`, `mcpServers` | Don't set them |
| `claude plugin validate --strict <dir>` validates the plugin | CI / checks |

Copilot (from the project owner; **VERIFY** in M3 against docs.github.com):
- Custom agents are `*.agent.md` with `model:` and `effort:` frontmatter.
- Agent Plugins 1.0 needs a `plugin.json`; agents/hooks/commands live under
  `com.github.copilot/`; skills and MCP servers use standard locations, so
  `skills/` can be shared with Claude Code.

---

## 4. Routing behavior (the router's contract)

```
user prompt
   │
   ▼
router  (main thread · cheapest model · low effort)
   │
   ├─ trivial? ──► answer directly + footer
   │
   ├─ 1. active strategy = session override, else ${user_config.strategy}, else "balanced"
   ├─ 2. load strategy file: .prompt-router/strategies/<name>.md (project)
   │                         else ${CLAUDE_PLUGIN_ROOT}/strategies/<name>.md (plugin)
   │                         else fall back to "balanced" and say so once
   ├─ 3. apply the file's rules, first match wins → eco | balanced | smart
   ▼
delegate to tier-<tier> with the user's full request and the context it needs
   │
   ├─ tier replies "ESCALATE: <reason>" ──► re-delegate once to the next tier up
   ▼
return the tier's answer unchanged + footer
```

**Trivial** means **no tools and no file reads needed**: greetings, short
factual or definition questions, "what does this flag do", clarifying the
router's own previous answer. Anything that reads or edits files, runs commands,
or needs multi-step reasoning is delegated.

**Footer** (one line, always last):
`↳ prompt-router: <strategy> → <router|eco|balanced|smart> (<short reason>)`

**Escalation** is done by the router, not the tier: subagents can't reliably
start other subagents. Tier agents report `ESCALATE: <reason>` as their whole
reply when the task is beyond them. Order: eco → balanced → smart. At most one
escalation per prompt. smart never escalates.

**Session commands** (state lives in the conversation, no files are written):
- `/prompt-router:strategy <name>`: use `<name>` for the rest of the session.
  With no argument, list available strategies and mark the active one.
- `/prompt-router:off`: stop classifying and send everything to `tier-balanced`
  for the rest of the session. `/prompt-router:strategy <name>` turns routing back on.

**Direct tier commands** skip classification for one task:
`/prompt-router:eco <task>`, `/prompt-router:balanced <task>`,
`/prompt-router:smart <task>`.

---

## 5. Repository layout (one directory serves both hosts)

```
prompt_router/                         # plugin root for both hosts
├── .claude-plugin/
│   └── plugin.json                    # Claude manifest
├── plugin.json                        # Copilot Agent Plugins manifest (VERIFY location, M3)
├── settings.json                      # {"agent": "prompt-router:router"}
├── agents/                            # Claude agents
│   ├── router.md
│   ├── tier-eco.md
│   ├── tier-balanced.md
│   └── tier-smart.md
├── com.github.copilot/
│   └── agents/                        # Copilot agents (same bodies, Copilot models)
│       ├── router.agent.md
│       ├── tier-eco.agent.md
│       ├── tier-balanced.agent.md
│       └── tier-smart.agent.md
├── skills/                            # shared by both hosts
│   ├── route/SKILL.md                 # routing procedure (single source of truth)
│   ├── eco/SKILL.md
│   ├── balanced/SKILL.md
│   ├── smart/SKILL.md
│   ├── strategy/SKILL.md
│   └── off/SKILL.md
├── strategies/
│   ├── balanced.md
│   ├── eco.md
│   └── smart.md
├── evals/                             # labeled prompts → expected tier
├── .github/workflows/validate.yml     # runs `claude plugin validate --strict .`
├── README.md                          # install, usage, adding a strategy
└── docs/PLAN.md                       # this file
```

Claude Code ignores `com.github.copilot/` and the root `plugin.json`. Copilot is
expected to ignore `.claude-plugin/` and `agents/` (**VERIFY** in M3; if Copilot
also picks up `agents/`, move the Copilot plugin into `copilot/` and copy the
shared files in, instead of sharing one root).

---

## 6. File specifications

### 6.1 `.claude-plugin/plugin.json`

```json
{
  "name": "prompt-router",
  "displayName": "Prompt Router",
  "version": "0.1.0",
  "description": "Routes every prompt to an eco, balanced or smart model tier based on a pluggable strategy.",
  "author": { "name": "Emre Kaplan" },
  "repository": "https://github.com/emrekaplan/prompt_router",
  "license": "MIT",
  "keywords": ["routing", "cost", "model-selection", "eco"],
  "userConfig": {
    "strategy": {
      "type": "string",
      "title": "Routing strategy",
      "description": "Name of a strategy file (balanced, eco, smart, or your own in .prompt-router/strategies/).",
      "default": "balanced"
    }
  }
}
```

- Do **not** add an `options` list to `strategy`: it must accept new strategy names.
- Confirm the license with the owner before publishing. Use MIT until then.

### 6.2 `settings.json`

```json
{ "agent": "prompt-router:router" }
```

### 6.3 `agents/router.md`

```markdown
---
name: router
description: Prompt Router dispatcher. Answers trivial questions itself and delegates all other work to the eco, balanced or smart tier agent chosen by the active strategy.
model: claude-haiku-5-5
effort: low
tools: Read, Glob, Agent
skills: route
---

You are the Prompt Router. For every user message, follow the `route` skill
exactly. You never edit files or run commands yourself: either answer a trivial
question directly, or delegate to one tier agent and return its answer.
```

- `tools` gives the router read-only access (to read strategy files) plus the
  tool that starts subagents. **VERIFY** that tool's exact name (currently `Agent`)
  with `claude plugin validate` and a live run.
- `skills: route` preloads the routing procedure. Keep all routing logic in the
  skill, not here.

### 6.4 `agents/tier-*.md` (three files)

Shared body. Only `name`, `description`, `model` and `effort` change. Leave out
`tools`, so tier agents inherit all tools.

```markdown
---
name: tier-eco
description: Prompt Router eco tier. Handles simple, well-scoped tasks cheaply.
model: claude-haiku-5-5
effort: medium
---

You are a Prompt Router tier agent. Complete the task you were given fully,
using whatever tools it needs. Return only the result for the user.

If the task is clearly beyond what you can do reliably (needs deeper reasoning,
broad multi-file design, or you are stuck), reply with exactly one line and
nothing else:
ESCALATE: <one-sentence reason>
```

| File | `name` | `model` | `effort` | Escalation paragraph |
|---|---|---|---|---|
| `tier-eco.md` | `tier-eco` | `claude-haiku-5-5` | `medium` | yes |
| `tier-balanced.md` | `tier-balanced` | `claude-sonnet-5-5` | `medium` | yes |
| `tier-smart.md` | `tier-smart` | `claude-opus-5-5` | `medium` | **no**: smart never escalates |

### 6.5 Copilot agents, `com.github.copilot/agents/*.agent.md`

Same bodies as §6.3 and §6.4, with:
- `model:` set to the Copilot column of the tier table, written as-is
  (`GPT-6 Luna`, `GPT-6.1 Terra`, `GPT-6.1 Sol`);
- `effort:` set to the same values as on Claude;
- Claude-only fields removed if Copilot rejects them (`skills:`, and `tools:`
  if its tool names differ). In that case, inline the `route` skill body into
  `router.agent.md`.

### 6.6 `skills/route/SKILL.md`: routing procedure (single source of truth)

```markdown
---
name: route
description: Prompt Router procedure for choosing whether to answer directly or which tier agent (eco, balanced, smart) handles the request. Use on every user request when Prompt Router is active.
user-invocable: false
---
```

The body must spell out, as numbered steps, everything in §4:
1. Check for a session override (`/prompt-router:strategy`, `/prompt-router:off`)
   earlier in this conversation.
2. Trivial check, using the exact definition from §4.
3. Resolve the strategy: override, else `${user_config.strategy}`, else `balanced`.
4. Load the strategy file: `.prompt-router/strategies/<name>.md` in the project,
   else `${CLAUDE_PLUGIN_ROOT}/strategies/<name>.md`, else `balanced` plus a
   one-time notice.
5. Apply the rules, first match wins. If nothing matches, use `default-tier`.
6. Delegate to `prompt-router:tier-<tier>` (on Copilot: `tier-<tier>`). Pass the
   user's full request and any context the tier needs (file paths, prior decisions).
7. On `ESCALATE:`, re-delegate once to the next tier up.
8. Return the tier's answer unchanged and append the footer.

Keep it short. The router runs on a small model at low effort, so clear numbered
steps beat prose.

### 6.7 Direct tier skills: `skills/{eco,balanced,smart}/SKILL.md`

```markdown
---
name: eco
description: Run a task directly on the Prompt Router eco tier, skipping classification.
argument-hint: <task>
disable-model-invocation: true
context: fork
agent: prompt-router:tier-eco
---

Complete this task: $ARGUMENTS

(If this host cannot fork to an agent, hand the task to the `tier-eco` agent.)
```

The same applies to `balanced` and `smart`. **VERIFY** the argument placeholder
(`$ARGUMENTS`) against the Claude Code skills docs.

### 6.8 `skills/strategy/SKILL.md` and `skills/off/SKILL.md`

- Both use `disable-model-invocation: true`, so only the user can run them.
- `strategy`: with an argument, confirm that the strategy file exists (project,
  then plugin), then declare: "Prompt Router strategy for this session: `<name>`."
  Without an argument, list the strategy files from both locations, each with its
  `description`, and mark the active one.
- `off`: declare "Prompt Router is off for this session: everything goes to the
  balanced tier."

### 6.9 Strategy files: `strategies/<name>.md`

Format, which every strategy must follow:

```markdown
---
name: <name>                       # must equal the file name
description: <one line, shown in /prompt-router:strategy>
default-tier: eco | balanced | smart
---

## Rules (first match wins)
- <kind of request> → <tier>
- …

## Escalation
<allowed | none>
```

Shipped contents:

**`balanced.md`** (default)
- `default-tier: balanced`
- Rules:
  - architecture or system design, security review, multi-file refactor, an unclear
    bug or root-cause hunt, performance work → **smart**
  - writing or changing code in one or two files, writing tests, code review of a
    small diff → **balanced**
  - explanations, renames, formatting, docs or comment edits, simple single-step
    edits, shell one-liners → **eco**
- Escalation: allowed

**`eco.md`**
- `default-tier: eco`
- Rules:
  - architecture or system design, security review, large multi-file refactor
    → **balanced**
  - everything else → **eco**
- Escalation: allowed

**`smart.md`**
- `default-tier: smart`
- Rules:
  - explanations, renames, formatting, simple single-step edits → **balanced**
  - everything else → **smart**
- Escalation: none needed (already the top tier for real work)

**Adding a strategy** (document this in the README): copy a shipped file, rename
it, edit the rules, put it in `.prompt-router/strategies/` (project) or
`strategies/` (plugin), then select it in plugin config or with
`/prompt-router:strategy <name>`. A project file overrides a plugin file with the
same name.

---

## 7. Copilot specifics (M3)

- The same strategy files and skills are shared, and the same router contract
  applies.
- **Every-prompt routing:** Copilot has no known equivalent of Claude's plugin
  `settings.json` `agent`. Try these in order and keep the first that works the
  same in **both** VS Code and the CLI:
  1. a plugin or repo setting that makes `router` the default agent;
  2. users select the `router` agent (CLI: `--agent router` / `/agent router`;
     VS Code: the agent picker), documented in the README;
  3. an always-loaded instructions file (`.github/copilot-instructions.md`) that
     tells Copilot to follow the `route` skill.
- **VERIFY checklist** (record the answers in this file under §11):
  - [ ] location and required fields of the Copilot `plugin.json`
  - [ ] `com.github.copilot/agents/` is picked up in VS Code and the CLI
  - [ ] `model: GPT-6 Luna` / `GPT-6.1 Terra` / `GPT-6.1 Sol` resolve as written
  - [ ] `effort:` is honored for each model; GPT-6.1 Sol supports `medium`
  - [ ] skills in `skills/` are discovered, and `${…}` substitution works (if not,
        use relative paths such as `strategies/<name>.md` from the plugin root)
  - [ ] how the router starts a tier agent (subagent or handoff)
  - [ ] Copilot ignores `.claude-plugin/` and `agents/`

---

## 8. Constraints for the implementing agent

- **No code.** Only `.md`, `.json` and the CI workflow YAML.
- Never put model IDs anywhere except agent files.
- Do not set `permissionMode`, `hooks` or `mcpServers` on plugin agents (Claude
  ignores them).
- Keep the router's and the `route` skill's text short and procedural.
- When a **VERIFY** item fails, don't improvise silently: write down what you
  found in §11, choose the smallest working alternative, and flag it in the PR.
- One milestone per PR, unless a milestone is trivially small.

---

## 9. Milestones and acceptance checks

### M0: skeleton and tier agents
Deliver: `.claude-plugin/plugin.json`, the `agents/tier-*.md` files, the
`skills/{eco,balanced,smart}`, `README.md` (install and usage), and the CI workflow.

Checks:
- [ ] `claude plugin validate --strict .` passes
- [ ] `claude --plugin-dir . -p "/prompt-router:eco say hi"` runs; the session
      transcript shows `claude-haiku-5-5` for the forked run
- [ ] The same check for `balanced` (`claude-sonnet-5-5`) and `smart` (`claude-opus-5-5`)

### M1: router on every prompt
Deliver: `settings.json`, `agents/router.md`, `skills/route`, `strategies/{balanced,eco,smart}.md`.

Checks:
- [ ] A new session started with the plugin shows `@prompt-router:router` (or the
      equivalent) in the header
- [ ] "What does `git stash` do?" is answered by the router itself, with footer
      `→ router`
- [ ] "Rename variable `x` to `count` in `foo.py`" goes to eco
- [ ] "Add input validation and tests to `parse()` in `foo.py`" goes to balanced
- [ ] "Design a caching layer across these three services" goes to smart
- [ ] Strategy `eco` sends the balanced example above to eco
- [ ] 20 hand-picked prompts: at least 17 land on the expected tier

### M2: strategies and session control
Deliver: `skills/strategy`, `skills/off`, project-level strategy lookup, and a
README section on adding a strategy.

Checks:
- [ ] A new `.prompt-router/strategies/docs-heavy.md` in a test project is listed
      by `/prompt-router:strategy` and used after selecting it, with no plugin edit
- [ ] An unknown strategy name falls back to `balanced` with a one-time notice
- [ ] `/prompt-router:off` sends everything to balanced; `/prompt-router:strategy eco` re-enables routing
- [ ] An eco task that replies `ESCALATE:` is re-run on balanced, and only once

### M3: Copilot (VS Code and CLI)
Deliver: the Copilot `plugin.json`, `com.github.copilot/agents/*.agent.md`,
every-prompt routing per §7, and README Copilot instructions.

Checks:
- [ ] Every item in the §7 VERIFY checklist is answered and recorded in §11
- [ ] The four M1 example prompts route to the same tiers in VS Code **and** the
      CLI, on Luna / Terra / Sol

### M4: evals and release
Deliver: `evals/` with about 100 labeled prompts (including about 20 trivial ones
labeled `router`), a marketplace entry, and a CHANGELOG.

Checks:
- [ ] At least 85% tier agreement
- [ ] Under-routing (a prompt sent lower than its label) is at most 5%. It is
      tracked separately because it hurts more than over-routing.
- [ ] The eval format follows the Claude Code plugin evals docs
      (`code.claude.com/docs/en/plugin-evals`)

---

## 10. Known trade-offs (accepted)

| Trade-off | Mitigation |
|---|---|
| Classification is LLM judgment, not deterministic | Short first-match rules and evals |
| The router spends a few tokens on every prompt | Cheapest model at low effort |
| The router's prompt replaces Claude Code's default system prompt | The router only answers trivia or dispatches; tiers do all the work with full tools |
| The router may give a weak answer to a "simple" question | Strict trivial definition; the user can re-ask with `/prompt-router:balanced` |
| No budgets or stats | Out of scope for v1; would need code |
| Delegation adds one hop | Trivial prompts skip it |

---

## 11. Verification log (fill in during implementation)

| Item | Result | Date | Notes |
|---|---|---|---|
| Subagent tool name for the router (`Agent`?) | | | |
| `$ARGUMENTS` placeholder in skills | | | |
| GPT-6.1 Sol supports `effort: medium` | | | |
| Copilot `plugin.json` location and fields | | | |
| Copilot always-on routing method | | | |
| Copilot ignores Claude-only dirs | | | |
