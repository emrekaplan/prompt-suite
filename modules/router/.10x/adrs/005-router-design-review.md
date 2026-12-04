# ADR-005: Pinned model IDs, savings estimate kept, plugin layout unchanged

**Status:** Accepted; decision 1 superseded by ADR-006 (2026-12-04)
**Date:** 2026-12-03
**Feature:** router-design-review
**Author:** Claude Code (repo review), approved by owner
**Related:** ADR-003 (estimated token savings)

## Context
A repository review raised four router design items:
1. Tier agents pin full model IDs (`claude-haiku-5-5`, `GPT-6 Luna`), so each model release needs edits.
2. The savings segment is arithmetic done by the router model (Haiku 5.5 at low effort).
3. The marketplace installs all of `router/`, including dev-only folders (`.10x/` 272K, `evals/` 908K, `docs/`, `tests/`).
4. Copilot agents set both `reasoningEffort` and `reasoning-effort`.

Facts checked on 2026-12-03:
- Claude Code subagent `model` accepts `sonnet`/`opus`/`haiku`/`fable`, a full model ID, or `inherit`. Aliases "resolve to the newest version on the Anthropic API and to an earlier version on some other providers" (for example, Bedrock `sonnet` = Sonnet 4.5). "To pin to a specific version, use the full model name." (code.claude.com/docs/en/sub-agents, /model-config)
- A marketplace plugin is copied into the plugin cache at install. Only the plugin directory is copied. No ignore list or `files` field is documented. A `source` may be any relative path inside the repository. (code.claude.com/docs/en/plugins/loading, /plugin-marketplaces)
- GitHub's custom-agent reference lists `model` but neither effort key. (docs.github.com/en/copilot/reference/custom-agents-configuration)
- Prompt Telemetry 1.2.0 measures real cost per routed tier (`prompt_telemetry routing`).

## Decision
1. **Keep pinned model IDs.** *(Superseded by ADR-006: aliases from `tiers.json`, token-only savings.)* The routing line names the model ("Sonnet 5.5"), and the savings ratios assume those exact prices. An alias would make both wrong on providers where it resolves to an older model, and would change cost silently when a new model ships. A model update stays a deliberate release: edit the tier agents and the routing-line table together. `tests/consistency.test.js` enforces the match.
2. **Keep the savings estimate.** It is the only feedback for users without telemetry, it is labelled `(est.)`, and its formulas are unit-tested. The README and `calculation_details.md` now point to `prompt_telemetry routing` for measured cost.
3. **Keep the plugin layout.** Moving the shipped files to `router/plugin/` would change the Copilot install path (`emrekaplan/prompt_suite:router`) for existing users and split `evals/` from the plugin root that `claude plugin eval .` runs against. The cost of the status quo is about 1.2 MB in the plugin cache. The release archives already exclude dev files for users who want a lean install.
4. **Keep both Copilot effort keys.** `docs/PLAN.md` records why both are set (CLI and VS Code read different keys). The current GitHub reference documents neither, so there is no basis to drop one.

## Alternatives Considered
| Alternative | Pros | Cons | Why Not |
|---|---|---|---|
| Model aliases | No edits on model releases | Wrong model name and savings on non-Anthropic providers; silent cost changes | Correctness over convenience |
| Remove the savings segment | Fewer tokens, no model arithmetic | No feedback without telemetry; reverses ADR-003 | Telemetry is optional |
| Savings opt-in option | User choice | More router instructions for a low-effort model; Copilot has no plugin options | Complexity |
| `router/plugin/` subfolder | Lean install | Breaking Copilot path; eval tooling risk; large path churn | Small gain |

## Consequences
### Positive
- Routing line and estimates stay accurate on every provider.
- No breaking change for installed users.
### Negative
- Each model release still needs a manual edit (covered by the release checklist).
- Marketplace installs carry dev files.
### Risks
- Users trust the estimate over measured cost → mitigated by the `(est.)` label and the pointer to telemetry.

## Revisit when
- Claude Code documents a plugin ignore list or `files` field (then exclude dev folders without moving them).
- Copilot documents its effort key (then keep only that one).
