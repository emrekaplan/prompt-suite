# Savings calculation details

Every routed reply can end with an estimated savings segment:

```text
↳ balanced → eco · Haiku · low · single-file rename · saved ~-100% in / ~40% out tokens (est.)
```

The numbers are **estimates of token counts, not measurements and not cost**.
The plugin is markdown-only and cannot read real token counts (see
`docs/PLAN.md` §1, non-goals). The router computes the figures from the
formulas below. For measured tokens per tier, use [Prompt Telemetry](https://github.com/emrekaplan/prompt-suite/tree/main/modules/telemetry):
`prompt_telemetry routing` compares each tier's measured tokens per prompt with unrouted prompts.

Read it as: "compared with sending this prompt straight to a model, routing
used ~100% more input tokens and ~40% fewer output tokens."

## 1. Baseline (what would have run without the router)

**The same prompt, sent once to a model at medium effort (the tiers' default),
without STE.** No prices are involved, so the baseline does not depend on which
model it is, and the figure is the same on Claude Code and GitHub Copilot.

Up to 1.4 the estimate was price-weighted against Opus 5.5. Since 1.5 the tiers
use model aliases that follow new models, so fixed prices would go stale; the
estimate now counts tokens only (ADR-006).

## 2. Formulas

Inputs the router knows:

- `T`: tier calls. 0 for a trivial or direct eco answer (the router answers
  itself), 1 when it delegated, 2 when it escalated (two tiers read the prompt;
  the first replied with a short `ESCALATE:` line).
- `k`: prompt size factor, `chars sent to a tier ÷ chars of the original prompt`.
  `k = 1` when STE is off (the prompt is passed unchanged). When STE is on, `k`
  is the router's estimate of the rewritten prompt's size.
- `f`: effort factor of the final answer's effort: `low` 0.6, `medium` 1.0,
  `high` 1.6, `xhigh` 2.2, `max` 3.0. A trivial or direct eco answer uses the router's effort.
- `s`: STE reply factor: 0.85 when STE is on, else 1.

```text
saved_in  = 100 × (1 − (1 + T × k)) = −100 × T × k
saved_out = 100 × (1 − f × s)
```

Rounding: nearest whole percent, written with `~`. Negative values mean routing
used **more** tokens than the baseline and are shown as `~-100%`, not hidden.

### Derivation

With `n` prompt tokens and `o` reply tokens at the baseline:

- **Input:** the baseline reads the prompt once (`n`). With the router, the
  router reads it once (`n`), as the main agent always does, and each tier call
  reads the sent copy (`k × n`). So `actual ÷ baseline = 1 + T × k`.
- **Output:** the final answer is `o × f × s` tokens. So `actual ÷ baseline =
  f × s`. The token count `o` cancels out, so no estimate of it is needed.

## 3. How each lever contributes

| Lever | Where it shows up |
|---|---|
| Lower effort | `f` (output: fewer thinking and answer tokens) |
| Leaner prompt (STE rewrite) | `k` (input: smaller second read) |
| Leaner reply (STE reply style) | `s` (output) |
| Router's second read | `T` (input: each tier call reads the prompt again) |
| Escalation | `T = 2` (input) |
| Cheaper model | not counted: it changes the price per token, not the count |

## 4. Lookup tables

Output saved, `saved_out = 100 × (1 − f × s)`:

| Effort | STE off | STE on |
|---|---|---|
| low | 40 | 49 |
| medium | 0 | 15 |
| high | -60 | -36 |
| xhigh | -120 | -87 |
| max | -200 | -155 |

Input saved, `saved_in = −100 × T × k`:

| Path | STE off (`k` = 1) | STE on, `k` = 0.8 |
|---|---|---|
| trivial or direct eco (`T` = 0) | 0 | 0 |
| delegated (`T` = 1) | -100 | -80 |
| escalated (`T` = 2) | -200 | -160 |

## 5. Worked examples

| Case | Computation | Shown |
|---|---|---|
| eco, medium, STE off | in `−1×1`; out `1−1` | `~-100% in / ~0% out` |
| eco, low, STE off | in `−1×1`; out `1−.6` | `~-100% in / ~40% out` |
| balanced, medium, STE on, `k`=0.8 | in `−1×.8`; out `1−.85` | `~-80% in / ~15% out` |
| smart, high, STE off | in `−1×1`; out `1−1.6` | `~-100% in / ~-60% out` |
| eco → balanced (escalated), medium | in `−2×1`; out `1−1` | `~-200% in / ~0% out` |
| trivial (router, low), STE off | in 0; out `1−.6` | `~0% in / ~40% out` |
| direct eco (router, low), STE on | in 0; out `1−.6×.85` | `~0% in / ~49% out` |

**Token check** (1,000-token prompt, 800-token reply at medium, balanced, STE off):

- Baseline: 1,000 in + 800 out.
- Routed: 1,000 (router) + 1,000 (tier) = 2,000 in; 800 out.
- Input: `2,000 ÷ 1,000` = 200% of baseline, so `~-100%`. Output: 100%, so `~0%`.

## 6. Assumptions (and how sure we are)

| # | Assumption | Confidence |
|---|---|---|
| A1 | At the same effort, tiers write about the same number of tokens for the same answer. Smaller models may be wordier or terser in practice | Medium |
| A2 | Effort factors (`low` 0.6, `medium` 1.0, `high` 1.6, `xhigh` 2.2, `max` 3.0) are **my estimates.** Anthropic documents that effort changes thinking depth and token spend but publishes no fixed ratios | Low |
| A3 | STE shortens replies by 15% (`s` = 0.85) | Low |
| A4 | `k` for STE is the router's own estimate of the rewritten size, not a measured token count | Low |
| A5 | Only the user's prompt and the reply are compared. Fixed context that both paths share (system prompt, CLAUDE.md, tool definitions, conversation history) is excluded. The router's own system prompt (about 1.5K tokens) and each tier's system prompt are **not** counted either, so real input on short prompts is higher than shown | Medium |
| A6 | Thinking tokens are part of output and are covered by `f` | Medium |
| A7 | Quality is assumed equal across the routed tier and the baseline. The figures say nothing about answer quality | By design |
| A8 | Price is ignored by design: a cheaper tier lowers the bill without lowering tokens. Measured tokens come from Prompt Telemetry | By design |
| A9 | The `off` command routes everything to balanced and makes no routing decision, so no savings segment is shown | By design |

## 7. Known limits

- Estimates only. For billing-grade numbers, read the `usage` fields of the
  API response or `/cost` in Claude Code.
- The router is a low-effort model doing arithmetic. Figures can be off by a
  few points. The formulas are simple on purpose.
- Router and tier outputs add a routing line of about 25 tokens, which is ignored.
