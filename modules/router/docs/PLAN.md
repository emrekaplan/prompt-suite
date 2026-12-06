# Prompt Router — Final Plan & Agent Brief

> **For the implementing agent.** This document is self-contained: every decision
> is final unless marked **VERIFY**. Build milestone by milestone (§9), run each
> milestone's checks before moving on, and stop and report if a **VERIFY** item
> turns out false. Do not add code (no Node, Python, shell scripts) — the plugin
> is markdown + JSON only.
>
> **Layout note (2026-12-06).** The router now lives in `modules/router/` of the
> `emrekaplan/prompt-suite` monorepo. Paths in this plan are relative to that
> folder, which is the plugin root. Marketplace manifest, CI and releases are
> at the suite root (§5). Dated entries in §11 describe the old `prompt_router`
> repository.
>
> **Strategy files follow [`docs/STRATEGY_FORMAT.md`](STRATEGY_FORMAT.md)** —
> the common, host-neutral format shared by Claude Code and Copilot. That file
> wins over anything in this plan about strategy file structure.

---

## 1. What we are building

**Prompt Router** is a plugin for **Claude Code** and **GitHub Copilot**
(VS Code + Copilot CLI). On every prompt, a cheap **router** agent either answers
a trivial question itself or reads the active **strategy**, picks a **model
tier** and **effort**, and hands the work to that tier's agent. Strategies are
plain Markdown files in a shared format, so new ones can be added without code.

### Non-goals (v1)
- No code of any kind; no hooks that run scripts.
- No API proxying or API keys. No prompt rewriting by default; v1.1 adds an
  opt-in STE-style rewrite (ADR-002).
- No editing the user's settings files. The chosen model and effort are
  applied per prompt by running the work in the matching tier agent.
- No stateful features (cost tracking, budgets, stats).

---

## 2. Final decisions

| Topic | Decision |
|---|---|
| Format | Markdown + JSON only (skills, agents, strategy files, manifests) |
| Strategy file format | [`docs/STRATEGY_FORMAT.md`](STRATEGY_FORMAT.md): plain headings, no front matter |
| Routing | **Every prompt**, via the `router` agent as the main-thread agent |
| Trivial prompts | Router answers them itself |
| Router model | Always the cheapest model at `low` effort, under every strategy |
| Default strategy | `balanced` |
| Shipped strategies | `balanced`, `eco`, `smart` |
| Model tiers | `eco`, `balanced`, `smart` (same names as the shipped strategies) |
| Routing vs. recommending | **Routes**: the chosen model + effort are applied to every prompt, not just suggested |
| Output | One **routing line** at the end of every reply (§4), e.g. `↳ balanced → smart · Opus 5.5 · medium · multi-file refactor` |
| Effort | Chosen **per rule** in the strategy (`low` / `medium` / `high`); tier agents carry a default |
| Hosts | Claude Code; Copilot in VS Code **and** Copilot CLI |
| Model + effort fields | Claude: `model:` + `effort:`. Copilot: `model:` + `reasoningEffort:` (CLI) and `reasoning-effort:` (VS Code); both are set. Changed in M3: the docs don't list `effort:` for Copilot |
| Copilot model names | Written exactly as given, e.g. `model: GPT-6.1 Sol` |

### Tier table (source of truth)

| Tier (strategy format) | Agent | Claude Code `model:` | Copilot `model:` | Default `effort:` |
|---|---|---|---|---|
| — | `router` | `claude-haiku-5-5` | `GPT-6 Luna` | `low` (fixed) |
| `eco` | `tier-eco` | `claude-haiku-5-5` | `GPT-6 Luna` | `medium` |
| `balanced` | `tier-balanced` | `claude-sonnet-5-5` | `GPT-6.1 Terra` | `medium` |
| `smart` | `tier-smart` | `claude-opus-5-5` | `GPT-6.1 Sol` | `medium` |

- Shipped strategies are designed so these defaults are what normally runs: eco
  uses eco at medium, balanced uses balanced at medium, and smart uses
  smart at medium. Rules may still pick `low` or `high` for a given prompt.
- Use the full Claude model IDs above, not aliases, so a change to an alias
  can't silently move a tier.
- Model IDs appear only in the agent files (including the router's display
  table, §6.6). Strategy files never name a model; they name a tier.
- GPT-6 Luna, GPT-6.1 Terra and GPT-6.1 Sol all support effort `low` /
  `medium` / `high`.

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
| When starting a subagent, a per-invocation `effort` overrides the agent's `effort` field (v2.1.292+); `CLAUDE_CODE_EFFORT_LEVEL` overrides both | Per-rule effort |
| Skill frontmatter: `description`, `context: fork`, `agent`, `disable-model-invocation`, `user-invocable`, `argument-hint`, … | Commands |
| `${user_config.KEY}` and `${CLAUDE_PLUGIN_ROOT}` are substituted in skill and agent bodies | Strategy lookup |
| `userConfig` fields need `type`, `title`, `description`; optional `default` | Strategy setting |
| Plugin subagents ignore `permissionMode`, `hooks`, `mcpServers` | Don't set them |
| `claude plugin validate --strict <dir>` validates the plugin | CI / checks |

Copilot (checked in M3 against the github/docs and microsoft/vscode-docs
sources, October 2026):
- Custom agents are `*.agent.md` with `model:` frontmatter. Effort is
  `reasoningEffort:` in Copilot CLI and `reasoning-effort:` in VS Code.
- An Agent Plugins 1.0 root `plugin.json` (with the canonical `$schema`) takes
  precedence over `.claude-plugin/plugin.json`. Agents then load only from
  `com.github.copilot/agents/`, skills from `skills/`.
- The CLI resolves model and effort as: explicit per-call value, then the
  user's `subagents` setting, then the agent file, then the session. A model
  or effort that can't be honored silently falls back to the session's value.
- There is no setting that makes a plugin agent the default.
- `${…}` placeholders are not substituted in agent or skill bodies.

---

## 4. Routing behavior (the router's contract)

```
user prompt
   │
   ▼
router  (main thread · cheapest model · low effort)
   │
   ├─ trivial? ──► answer directly + routing line
   │
   ├─ 1. active strategy = session override, else ${user_config.strategy}, else "balanced"
   ├─ 2. load strategy file: .prompt-router/strategies/<id>.md (project)
   │                         else ${CLAUDE_PLUGIN_ROOT}/strategies/<id>.md (plugin)
   │                         else fall back to "balanced" and say so once
   ├─ 3. "## Decision rules": first matching rule → tier + effort + reason
   │     no clear match → "## Escalation and fallback"
   ▼
delegate to tier-<tier> with the chosen effort and the user's full request
   │
   ├─ tier replies "ESCALATE: <reason>" ──► follow the strategy's escalation section (at most once)
   ▼
return the tier's answer unchanged + routing line
```

**Trivial** means a **question** that needs **no tools and no file reads**:
greetings, short factual or definition questions, "what does this flag do",
clarifying the router's own previous answer. A request to produce or change
something (code, text, a command or one-liner) is delegated even when
everything is in the message, as is anything that reads or edits files, runs
commands, or needs multi-step reasoning. The trivial check runs before the
strategy file is read, so it applies under every strategy.

**Routing line.** Exactly one line, always last in the reply, stating what was
**applied** (not merely recommended). Approved format:

```text
↳ <strategy> → <tier> · <model> · <effort> · <reason>
```

Examples:

```text
↳ balanced → smart · Opus 5.5 · medium · multi-file refactor
↳ balanced → router · Haiku 5.5 · low · trivial question
↳ eco → eco · GPT-6 Luna · medium · single-file rename
↳ smart → smart · Opus 5.5 · high · escalated: tier reported it was stuck
↳ balanced → balanced · GPT-6.1 Terra · medium (agent default) · fallback: no rule matched
```

- `<model>` is the display name from the table in `agents/router.md` (§6.6).
- `(agent default)` marks a run where the rule's effort could not be passed
  and the agent's default was used instead (Copilot fallback, §7).
- `escalated:` / `fallback:` prefixes on the reason show which path was taken.

**Escalation** is done by the router, not the tier: subagents can't reliably
start other subagents. A tier agent replies with only `ESCALATE: <reason>` when
the task is beyond it. The router then follows the strategy's
`## Escalation and fallback` section: a higher tier, higher effort, or both. At
most one escalation per prompt. `smart` at `high` is the ceiling.

**Session commands** (state lives in the conversation, no files are written):
- `/prompt-router:strategy <id>`: use `<id>` for the rest of the session. With
  no argument, list available strategies and mark the active one.
- `/prompt-router:off`: stop classifying and send everything to `tier-balanced`
  at its default effort for the rest of the session.
  `/prompt-router:strategy <id>` turns routing back on.

**Direct tier commands** skip classification for one task:
`/prompt-router:eco <task>`, `/prompt-router:balanced <task>`,
`/prompt-router:smart <task>`.

---

## 5. Repository layout (one directory serves both hosts)

```
modules/router/                        # plugin root for both hosts (in the prompt-suite repo)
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
├── strategies/                        # shared, host-neutral (STRATEGY_FORMAT.md)
│   ├── balanced.md
│   ├── eco.md
│   └── smart.md
├── evals/                             # labeled prompts → expected tier + effort
├── README.md                          # install, usage, adding a strategy
└── docs/
    ├── PLAN.md                        # this file
    └── STRATEGY_FORMAT.md             # shared strategy format (authoritative)
```

- Not in this folder: the Claude marketplace (`.claude-plugin/marketplace.json`,
  source `./modules/router`), the CI workflow (`.github/workflows/router-validate.yml`,
  called by `ci.yml`) and the release workflow are at the suite root.
- Keep `STRATEGY_FORMAT.md` in `docs/`, **not** in `strategies/`, so it is never
  listed or loaded as a strategy.
- Claude Code ignores `com.github.copilot/` and the root `plugin.json`. Copilot
  is expected to ignore `.claude-plugin/` and `agents/` (**VERIFY** in M3). If
  Copilot also picks up `agents/`, move the Copilot plugin into `copilot/` and
  copy the shared files in.

---

## 6. File specifications

### 6.1 `.claude-plugin/plugin.json`

```json
{
  "name": "prompt-router",
  "displayName": "Prompt Router",
  "version": "0.1.0",
  "description": "Routes every prompt to an eco, balanced or smart model tier based on a pluggable Markdown strategy.",
  "author": { "name": "Emre Kaplan" },
  "repository": "https://github.com/emrekaplan/prompt-suite",
  "license": "MIT",
  "keywords": ["routing", "cost", "model-selection", "eco"],
  "userConfig": {
    "strategy": {
      "type": "string",
      "title": "Routing strategy",
      "description": "Strategy ID (balanced, eco, smart, or your own in .prompt-router/strategies/).",
      "default": "balanced"
    }
  }
}
```

- Do **not** add an `options` list to `strategy`: it must accept new strategy IDs.
- Confirm the license with the owner before publishing. Use MIT until then.

### 6.2 `settings.json`

```json
{ "agent": "prompt-router:router" }
```

### 6.3 `agents/router.md`: the router and the routing procedure

```markdown
---
name: router
description: Prompt Router dispatcher. Answers trivial questions itself and delegates all other work to the eco, balanced or smart tier agent chosen by the active strategy.
model: claude-haiku-5-5
effort: low
tools: Read, Glob, Agent(prompt-router:tier-eco, prompt-router:tier-balanced, prompt-router:tier-smart)
---

<numbered routing procedure: see §6.6>
```

- **The routing procedure lives in this file's body**, which becomes the main
  thread's system prompt. M1 testing showed that `skills:` preloading does not
  apply when an agent runs as the main thread, so the procedure can't live
  only in a skill.
- `Agent(...)` limits the router to the three tier agents.
- The router must call `Agent` with `run_in_background: false`; otherwise the
  tier runs in the background and the router answers before it finishes.

### 6.4 `agents/tier-*.md` (three files)

Shared body. Only `name`, `description`, `model` and `effort` change. Leave out
`tools`, so tier agents inherit all tools. `effort` here is the default; the
router overrides it per prompt.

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
| `tier-smart.md` | `tier-smart` | `claude-opus-5-5` | `medium` | yes; the router may only raise effort to `high` |

### 6.5 Copilot agents, `com.github.copilot/agents/*.agent.md`

Same bodies as §6.3 and §6.4, with:
- `model:` set to the Copilot column of the tier table, written as-is
  (`GPT-6 Luna`, `GPT-6.1 Terra`, `GPT-6.1 Sol`);
- `effort:` set to the same defaults as on Claude;
- `tools:` uses Copilot aliases (`read`, `search`, `agent`); the router lists
  its tiers in `agents:`.
- Built in M3: `router.agent.md` is `agents/router.md`'s procedure with
  Copilot names, no `${…}` placeholders, and `(agent default)` handling. Its
  `name` is `prompt-router`, so `--agent prompt-router` selects it.

### 6.6 Routing procedure (in `agents/router.md`) and `skills/route/SKILL.md`

```markdown
---
name: route
description: Prompt Router procedure for choosing whether to answer directly or which tier (eco, balanced, smart) and effort handle the request. Use on every user request when Prompt Router is active.
user-invocable: false
---
```

`skills/route/SKILL.md` is only a pointer for when the router is not the main
agent: it tells Claude to read `${CLAUDE_PLUGIN_ROOT}/agents/router.md` and
follow its procedure. The router body must spell out, as numbered steps,
everything in §4:
1. Check for a session override: find the **latest** marker line in this
   conversation, either `Prompt Router strategy for this session: <id>` or
   `Prompt Router is off for this session` (printed by the commands in §6.8).
   Off → delegate to balanced with no effort override; the routing line reads
   `↳ off → balanced · <model> · medium · routing off`. If the current message
   is itself one of those commands, do it and don't route.
2. Trivial check, using the exact definition from §4.
3. Resolve the strategy ID: override, else the configured strategy (shown on
   its own line as ``Configured strategy: `${user_config.strategy}` ``), else
   `balanced` if that value is blank or still starts with `${`. The small router
   model misread a compact one-line version of this step in testing.
4. Load `.prompt-router/strategies/<id>.md` in the project, else
   `${CLAUDE_PLUGIN_ROOT}/strategies/<id>.md`. If neither can be read (missing
   or permission denied), use the built-in copy of the `balanced` rules in the
   router body, use `balanced` as the strategy ID (also in the routing line),
   and make the first line of the reply `Strategy <id> not found; using
   balanced.` unless it is already earlier in the conversation. If the file's
   content is already in the conversation from an earlier Read, the router
   may reuse it. The built-in copy must match
   `strategies/balanced.md`; an M4 check enforces this.
5. Read `## Decision rules`, take the **first** matching rule, and use its
   **Model tier**, **Effort** and **Reason**. If no rule clearly matches, apply
   `## Escalation and fallback`. Never invent a tier or effort value.
6. Delegate to `prompt-router:tier-<tier>` (on Copilot: `tier-<tier>`), passing
   the chosen effort as the per-invocation effort, plus the user's full request
   and any context the tier needs.
7. On `ESCALATE:`, apply `## Escalation and fallback` once.
8. Return the tier's answer unchanged, then the routing line (§4).

It also holds the **display table** used to fill `<model>` in the routing line:

| Tier | Claude Code | Copilot |
|---|---|---|
| eco | Haiku 5.5 | GPT-6 Luna |
| balanced | Sonnet 5.5 | GPT-6.1 Terra |
| smart | Opus 5.5 | GPT-6.1 Sol |

This table must match the agent files. An M4 check enforces that.

Keep the skill short. The router runs on a small model at low effort, so clear
numbered steps beat prose.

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

The same applies to `balanced` and `smart`. These run at the tier's default
effort. **VERIFY** the argument placeholder (`$ARGUMENTS`) against the Claude
Code skills docs.

### 6.8 `skills/strategy/SKILL.md` and `skills/off/SKILL.md`

- Both use `disable-model-invocation: true`, so only the user can run them.
- Session state is a **marker line** in the conversation; the router (§6.6
  step 1) uses the latest one. No files are written.
- `strategy`: with an argument, confirm that `<id>.md` exists (project, then
  plugin); if so, end with exactly `Prompt Router strategy for this session: <id>`.
  If not, say it wasn't found, list the IDs, and print no marker, so the
  current strategy stays. Without an argument, list
  `<id> — <Description> (project|plugin)` from both locations and mark the
  active one.
- `off`: end with exactly `Prompt Router is off for this session`.
- Neither adds a routing line or delegates.

### 6.9 Strategy files: `strategies/<id>.md`

All strategy files follow **[`docs/STRATEGY_FORMAT.md`](STRATEGY_FORMAT.md)**:
- no front matter;
- the required sections, in this order: `# <Strategy name>`, `## Metadata`,
  `## Objective`, `## Decision rules`, `## Escalation and fallback`,
  `## Routing line`;
- **ID** in `## Metadata` equals the file name without `.md`;
- rules are ordered-list items, each with nested **Model tier** /
  **Effort** / **Reason**, using only tiers `eco` | `balanced` | `smart`
  and efforts `low` | `medium` | `high`.

The three shipped files are **already written** in `strategies/` (`balanced.md`,
`eco.md`, `smart.md`). Use them as-is and don't change their rules without the
owner's approval. Summary:

**`balanced.md`** (default). Objective: good quality at moderate cost; Sonnet
for normal work.

| # | When | Tier | Effort |
|---|---|---|---|
| 1 | Architecture or system design, security review, multi-file refactor, unclear bug or root-cause hunt, performance work | smart | medium |
| 2 | Explanations, renames, formatting, docs or comment edits, simple single-step edits, shell one-liners | eco | medium |
| 3 | Writing or changing code in one or two files, writing tests, reviewing a small diff | balanced | medium |

Rules 2 and 3 were swapped in M2 (version 2): a rename also matches "changing
code in one file", so with first-match the eco rule was never reached.

Fallback: balanced at medium. Escalation: one step up a tier at the same effort.

**`eco.md`**. Objective: lowest cost that still finishes the task.

| # | When | Tier | Effort |
|---|---|---|---|
| 1 | Architecture or system design, security review, large multi-file refactor | balanced | medium |
| 2 | Everything else that needs tools or files | eco | medium |

Fallback: eco at medium. Escalation: eco → balanced at medium, and no further.

**`smart.md`**. Objective: best answer quality; cost is secondary.

| # | When | Tier | Effort |
|---|---|---|---|
| 1 | Explanations, renames, formatting, simple single-step edits | balanced | medium |
| 2 | Everything else | smart | medium |

Fallback: smart at medium. Escalation: raise smart effort to high.

Every file ends with the `## Routing line` section, copied exactly from the
format doc.

**Adding a strategy** (document this in the README, and link to the format
doc): copy a shipped file, give it a unique kebab-case ID and matching file
name, edit the Objective and rules, put it in `.prompt-router/strategies/`
(project) or `strategies/` (plugin), then select it in plugin config or with
`/prompt-router:strategy <id>`. A project file overrides a plugin file with the
same ID.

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
- **Per-rule effort on Copilot:** if a per-invocation effort can't be passed,
  the agent's `effort:` default applies. In that case, either:
  - add effort-specific variants only where a shipped rule needs them (for
    example `tier-smart-high.agent.md`), or
  - run at the agent default, marked `(agent default)` in the routing line.

  Record which approach was taken in §11.
- **VERIFY checklist** (record the answers in §11):
  - [x] location and required fields of the Copilot `plugin.json` (docs + CLI)
  - [x] `com.github.copilot/agents/` is the agent folder for Agent Plugins (docs only)
  - [ ] `model: GPT-6 Luna` / `GPT-6.1 Terra` / `GPT-6.1 Sol` resolve as written (needs a live run)
  - [x] effort field: not `effort:`; `reasoningEffort:` / `reasoning-effort:` (docs)
  - [~] a per-invocation effort can be passed: the CLI docs list a per-call value; the `task` tool's parameter is unconfirmed
  - [x] skills in `skills/` are discovered (CLI `skill list`); `${…}` is not substituted, so relative paths are used
  - [x] the router starts a tier as a subagent via the `task` tool (docs)
  - [x] Copilot ignores `.claude-plugin/` and `agents/` when the root manifest is Agent Plugins (docs + CLI version test)

---

## 8. Constraints for the implementing agent

- **No code.** Only `.md`, `.json` and the CI workflow YAML.
- Strategy files never name a model: tiers and efforts only.
- Model IDs live only in agent files (the router's display table included).
- Do not set `permissionMode`, `hooks` or `mcpServers` on plugin agents.
- Keep the router's text short and procedural.
- Reading a strategy from the plugin folder is outside the project, so Claude
  Code asks for permission the first time. Document the allow rule in the README
  (§README "Permissions"); never try to bypass it.
- When a **VERIFY** item fails, don't improvise silently: write down what you
  found in §11, choose the smallest working alternative, and flag it in the PR.
- One milestone per PR, unless a milestone is trivially small.

---

## 9. Milestones and acceptance checks

### M0: skeleton and tier agents
Deliver: `.claude-plugin/plugin.json`, the `agents/tier-*.md` files, the
`skills/{eco,balanced,smart}`, `README.md` (install and usage), and the
CI workflow.

Checks:
- [ ] `claude plugin validate --strict .` passes (run in `modules/router/`; CI also validates the suite marketplace at the root)
- [ ] `claude --plugin-dir . -p "/prompt-router:eco say hi"` runs; the session
      transcript shows `claude-haiku-5-5` for the forked run
- [ ] The same check for `balanced` (`claude-sonnet-5-5`) and `smart` (`claude-opus-5-5`)

### M1: router on every prompt
Deliver: `settings.json`, `agents/router.md` and `skills/route`. The
`strategies/{balanced,eco,smart}.md` files already exist; wire them in.

Checks:
- [ ] Each strategy file has the six required sections in order, and its ID
      matches the file name
- [ ] A new session started with the plugin shows `@prompt-router:router` (or the
      equivalent) in the header
- [ ] Every reply ends with exactly one routing line in the approved format
- [ ] "What does `git stash` do?" is answered by the router itself
- [ ] "Rename variable `x` to `count` in `foo.py`" goes to eco at medium
- [ ] "Add input validation and tests to `parse()` in `foo.py`" goes to balanced at medium
- [ ] "Design a caching layer across these three services" goes to smart at medium
- [ ] Under `eco`, the balanced example above goes to eco
- [ ] A rule's effort reaches the tier: a test strategy whose rule says `high`
      shows a high-effort run in the transcript
- [ ] 20 hand-picked prompts: at least 17 land on the expected tier and effort

### M2: strategies and session control
Deliver: `skills/strategy`, `skills/off`, project-level strategy lookup, and a
README section on adding a strategy.

Checks:
- [x] A new `.prompt-router/strategies/docs-heavy.md` in a test project, written
      in the shared format, is listed by `/prompt-router:strategy` and used after
      selecting it, with no plugin edit
- [x] An unknown strategy ID falls back to `balanced` with a one-time notice
- [x] `/prompt-router:off` sends everything to balanced; `/prompt-router:strategy eco` re-enables routing
- [x] An eco task that replies `ESCALATE:` is re-run per the strategy's
      escalation section, and only once

### M3: Copilot (VS Code and CLI)
Deliver: the Copilot `plugin.json`, `com.github.copilot/agents/*.agent.md`,
every-prompt routing and the per-rule effort approach per §7, and README
Copilot instructions.

Checks:
- [ ] Every item in the §7 VERIFY checklist is answered and recorded in §11
- [ ] The four M1 example prompts route to the same tiers in VS Code **and** the
      CLI, on Luna / Terra / Sol, with matching routing lines

### M4: evals and release
Deliver: `evals/` with about 100 labeled prompts (including about 20 trivial ones
labeled `router`), a marketplace entry, and a CHANGELOG.

Checks:
- [x] At least 85% tier agreement, and at least 80% tier-plus-effort agreement
- [x] Under-routing (a prompt sent lower than its label) is at most 5%. It is
      tracked separately because it hurts more than over-routing.
- [x] The router's display table matches the tier agents' `model:` values, and
      its built-in `balanced` rules match `strategies/balanced.md`
- [x] The eval format follows the Claude Code plugin evals docs
      (`code.claude.com/docs/en/plugin-evals`)

---

## 10. Known trade-offs (accepted)

| Trade-off | Mitigation |
|---|---|
| Classification is LLM judgment, not deterministic | Short first-match rules and evals |
| The router spends a few tokens on every prompt | Cheapest model at low effort |
| The router's prompt replaces Claude Code's default system prompt | The router only answers trivia or dispatches; tiers do all the work with full tools |
| The router may give a weak answer to a "simple" question | Strict trivial definition; the user can re-ask with `/prompt-router:balanced` |
| A routing line on every reply | One line; reason kept to a few words |
| Per-rule effort may not be supported on Copilot | Effort-specific agent variants, or the agent default (§7) |
| No budgets or stats | Out of scope for v1; would need code |
| Delegation adds one hop | Trivial prompts skip it |

---

## 11. Verification log (fill in during implementation)

| Item | Result | Date | Notes |
|---|---|---|---|
| Subagent tool name for the router (`Agent`?) | `Agent` | 2026-10-27 | Docs + M1 runs; `Agent(prompt-router:tier-…)` allowlist works for the main-thread router |
| `skills:` preload for a main-thread agent | Not applied | 2026-10-27 | Neither `route` nor `prompt-router:route` was injected; procedure moved into `agents/router.md` |
| `Agent` default runs in background | Yes | 2026-10-27 | Router passes `run_in_background: false` |
| `${user_config.strategy}` / `${CLAUDE_PLUGIN_ROOT}` in agent body | Substituted | 2026-10-27 | `user_config` only for an installed plugin; `--plugin-dir` leaves the placeholder, so the router falls back to `balanced` |
| Reading plugin strategy files | Needs permission | 2026-10-27 | Outside the project; one-time prompt interactively, denied in `-p`. README documents `Read(~/.claude/plugins/**)` |
| Per-invocation `effort` reaches Claude tier agents | Works | 2026-10-27 | Test strategy rule `high` → subagent transcript records `effort: high` |
| `$ARGUMENTS` placeholder in skills | Works | 2026-10-27 | Confirmed in Claude Code skills docs; used by the M0 tier skills |
| Skill `agent: prompt-router:tier-<tier>` resolves to the plugin agent | Works | 2026-10-27 | M0 live runs on Claude Code 2.1.311: eco → `claude-haiku-5-5`, balanced → `claude-sonnet-5-5`, smart → `claude-opus-5-5` (`modelUsage` in `-p --output-format json`) |
| Tier agent `effort: medium` applied | Works | 2026-10-27 | Router passes `effort: medium` from the rules; seen in the transcripts |
| GPT-6.1 Sol effort levels | low / medium / high | 2026-10-27 | Confirmed by project owner |
| M1 20-prompt check (balanced) | 18/20 | 2026-10-27 | Misses: shell one-liner answered by the router instead of eco; "review for bugs and fix" sent to smart instead of balanced (over-routing). Trivial-answer strategy label fixed after the run |
| M1 eco strategy | Works | 2026-10-27 | Installed plugin with `strategy: eco`: "validation and tests" went to eco |
| M2 project strategy | Works | 2026-10-27 | `docs-heavy.md` in `.prompt-router/strategies/`: listed as `(project)`, selected, docs task → balanced high, rename → eco |
| M2 session commands | Work | 2026-10-27 | Unknown `nope` rejected with no marker; `off` → `↳ off → balanced · … · routing off`; `strategy eco` re-enables routing; `strategy smart` → simple asks go to balanced |
| M2 unknown configured strategy | Works | 2026-10-27 | Installed with `strategy: nope`: balanced rules, line shows `balanced`, notice first line 3/3 after making it an explicit step-8 rule (was 0/1, then 1/2) |
| M2 escalation | Once | 2026-10-27 | Forced `ESCALATE:` → eco then balanced (`escalated:` reason), no second escalation |
| M2 balanced rule order | Fixed | 2026-10-27 | Renames went to balanced (rule 2 matched first). Swapped rules 2/3 in `balanced.md` and the built-in copy; renames → eco 2/2, code + tests → balanced 2/2 |
| Strategy content reuse | Allowed | 2026-10-27 | After listing, all strategy files are in context; router reuses the content of the active one instead of re-reading |
| Copilot `plugin.json` location and fields | Root, Agent Plugins 1.0 `$schema`; closed schema (no `userConfig`) | 2026-10-27 | CLI 1.0.104 `plugin list` shows the root manifest's version, not `.claude-plugin`'s |
| Copilot effort field | `reasoningEffort` (CLI), `reasoning-effort` (VS Code) | 2026-10-27 | **Differs from the plan's `effort:`**. Both keys are set in every `.agent.md` |
| Copilot per-invocation effort / approach taken | Per call if the tool takes it, else agent default | 2026-10-27 | Line shows `medium (agent default)` when the rule's effort couldn't be passed. No effort-variant agents |
| Copilot always-on routing method | User selects the router | 2026-10-27 | No default-agent setting in CLI or VS Code docs. `--agent prompt-router` / agents dropdown |
| Copilot ignores Claude-only dirs | Yes (docs) | 2026-10-27 | Agent Plugins manifest wins over `.claude-plugin/`; agents only from `com.github.copilot/agents/` |
| Copilot skills discovered | Yes | 2026-10-27 | CLI `skill list`: balanced, eco, off, route, smart, strategy (no prefix) |
| Copilot live routing (M3 check 2) | Not run | 2026-10-27 | This environment's GitHub token is repo-scoped and Copilot rejects it. Needs a run by the owner |
| M4 smoke evals (12 cases × 3) | 36/36 | 2026-10-28 | Before the router fix eco was 4/9: inline edits and one-liners answered by the router. Fixed by making only questions trivial |
| M4 full evals (100 cases × 3, balanced) | Gates pass | 2026-10-28 | tier 0.987, tier+effort 0.983, under-routing 0.007, format 1.00, escalated 0.007, router no-delegation 60/60, 0 errored runs, $11.19 on Claude Code 2.1.312 |
| M4 display tables and built-in rules | Match | 2026-10-28 | Both routers' tables match the tier agents' `model:`; step 5b matches `strategies/balanced.md` |
| STE evals (7 cases × 3, STE on) | 20/21 | 2026-10-28 | Miss `ste-off-eco-rename` was noise: re-run 8/8. $0.25 |
| STE-off smoke regression (12 × 3) | 36/36 | 2026-10-28 | $1.41 |
| Strategy-level STE and session override | Works | 2026-10-28 | `## Writing style` `on` shows ` · STE`; session `off` marker wins |
| Full 100-case regression with STE off (1.1.0) | Not run | 2026-10-28 | Stopped by the owner before it wrote results. Last full run (1.0.0): tier 0.987, tier+effort 0.983, under-routing 0.007 |
