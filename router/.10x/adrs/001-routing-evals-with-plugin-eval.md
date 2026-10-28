# ADR-001: Routing evals with `claude plugin eval` and regex graders on the routing line

**Status:** Accepted
**Date:** 2026-10-28
**Feature:** m4-evals-release
**Author:** 10x-Team (Architect + Staff Engineer)

## Context
- M4 needs ~100 labeled prompts and three gates: tier ≥ 85%, tier+effort ≥ 80%, under-routing ≤ 5%.
- The plugin is Markdown + JSON only (PLAN §1, §8). No scripts in the plugin.
- Claude Code 2.1.312 ships `claude plugin eval` with `case.yaml`, deterministic graders (`regex`, `tool_used`, …) and JSON results.
- Spike: a path-target eval run loads the router as main agent, reads `strategies/balanced.md`, delegates via `Agent`. ~$0.03 and 21 s per balanced run.
- Every reply ends with one routing line: `↳ <strategy> → <tier> · <model> · <effort> · <reason>`. It is a stable, machine-readable signal.

## Decision
1. **One `case.yaml` per prompt** under `evals/routing/<label>/<case>/`. No `prompt.md`; the prompt is `execution.prompt`. Tags: the label tier, plus `smoke` on ~12 cases.
2. **Free graders only** (no `llm` judge), all on `last_message` unless noted:
   - `format`: the reply ends with a valid routing line.
   - `one-line`: exactly one `↳ ` in the reply (`count:1`).
   - `tier`: `→ <label> · `.
   - `tier-effort`: `→ <label> · <model> · <effort> · `.
   - `no-under-route` (eco/balanced/smart labels): lower tiers absent (`not_contains`).
   - `no-escalation`: `· escalated:` absent (diagnostic).
   - Router labels: `no-delegation` = `tool_used Agent` with `min: 0, max: 0`.
3. **Always `--ablation none`.** Without the plugin there is no routing line, so Δ is meaningless and doubles cost.
4. **Metrics from the JSON result with a documented `jq` command** in `evals/README.md`: per-grader pass rate over all runs. Under-routing = failed `no-under-route` runs ÷ all runs.
5. **CI:** a separate `workflow_dispatch`-only workflow (`evals.yml`) using an `ANTHROPIC_API_KEY` secret, `--max-cost-usd`, and a `jq` gate step. The push/PR workflow stays free.
6. Runs grant `--allow-tools Edit Write` so tiers can finish edits in the temp workspace instead of escalating on denied tools. No `Bash`.

## Alternatives Considered
| Alternative | Pros | Cons | Why Not |
|---|---|---|---|
| Custom script harness (Node/Python) | Full control of metrics | Adds code; violates PLAN constraint | Plugin must stay code-free |
| `llm` graders judging the tier | Tolerates format drift | Costs judge calls; noisy; format drift is itself a bug | Routing line is deterministic text |
| One suite per metric, gate on `--threshold` | No `jq` | 3× runs/cost; threshold is per case, not aggregate | Cost and wrong semantics |
| `prompt.md` + `graders/*.md` layout | Docs' default | ~6 files per case → ~600 files | One `case.yaml` per case is compact |
| Run evals on every push | Catches regressions early | ~$10–25 per run on the owner's key | Manual trigger is enough pre-1.0 |

## Consequences
### Positive
- Zero judge cost; deterministic grading; reproducible numbers.
- Same suite runs locally and in CI.
- STE v1.1 can reuse it (same tier with STE on/off).

### Negative
- Metrics need `jq` (a documented command, not shipped code).
- Only the `balanced` strategy is covered (path targets can't set `userConfig`).
- Final tier is graded: an escalation counts as a miss even if the first decision was right.

### Risks
- Tiers escalate because of the empty workspace → inflated misses. Mitigation: self-contained prompts (inline code), `Edit`/`Write` granted, `no-escalation` diagnostic.
- Routing-line format change breaks every grader. Mitigation: that is the point — the format is a contract (STRATEGY_FORMAT.md).
- `plugin eval` is early access; flags may change. Mitigation: pin the Claude Code version in the workflow.

## Dependencies
- Claude Code ≥ 2.1.312 with `plugin eval`; `jq` on the runner.
- Constrains STE (ADR-002): it must keep the routing line parseable (the `· STE` marker sits before the reason).
