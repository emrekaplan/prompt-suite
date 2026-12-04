# Savings calculation details

Every routed reply can end with an estimated savings segment:

```text
↳ balanced → eco · Haiku 5.5 · medium · single-file rename · saved ~95% in / ~98% out (est.)
```

The numbers are **estimates, not measurements**. The plugin is markdown-only
and cannot read real token counts (see `docs/PLAN.md` §1, non-goals). The
router computes the figures from the formulas below. For measured cost per
tier, use [Prompt Telemetry](https://github.com/emrekaplan/prompt_suite/tree/main/telemetry): `prompt_telemetry routing`
re-prices the same calls at the baseline model.

Read it as: "compared with running this prompt on the baseline model, the
price-weighted input tokens were ~95% lower and the price-weighted output
tokens ~98% lower."

## 1. Baseline (what you would have paid without the router)

**Opus 5.5 at medium effort (its default), for every prompt.** This is the
"always use the best model" setup. It gives the largest and most defensible
number. A different baseline changes every figure (see §8).

## 2. Reference values

Anthropic first-party API prices, USD per 1M tokens (Claude model pricing
table, checked 2026-12-04; check
<https://platform.claude.com/docs/en/about-claude/pricing> for current rates).

| Model | Input | Output | Price ratio `r` vs baseline |
|---|---|---|---|
| Haiku 5.5 (router, eco) | 0.10 | 0.50 | 0.025 |
| Sonnet 5.5 (balanced) | 2.00 | 10.00 | 0.5 |
| Opus 5.5 (smart, baseline) | 4.00 | 20.00 | 1.0 |

- Input and output ratios are equal for these three models, so one `r` serves both.
- Haiku 5.5 prompts over 100K tokens cost $0.50 / $2.50. Ignored here (typical
  prompts are far below 100K).

GitHub Copilot tiers (GPT-6 Luna, Terra, Sol): **no official prices are used.**
The same ratios (0.025 / 0.5 / 1.0) are assumed by tier position. Treat
Copilot figures as indicative only.

Google reference prices are not used; Anthropic's table covers every Claude tier.

## 3. Formulas

Inputs the router knows:

- `r`: price ratio of the tier that ran (table above). On escalation, input
  uses the **sum** of both tiers' `r` (both read the prompt); output uses only
  the final tier (the first tier replied with a short `ESCALATE:` line).
- `f`: effort factor of the effort used: `low` 0.6, `medium` 1.0, `high` 1.6.
- `s`: STE reply factor: 0.85 when STE is on, else 1.
- `k`: prompt size factor: `chars sent to tier ÷ chars of the original prompt`.
  `k = 1` when STE is off (the prompt is passed unchanged). When STE is on,
  `k` is the router's estimate of the rewritten prompt's size.
- Router overhead: the Haiku router reads the original prompt, costing `0.025`
  of the baseline's input.

```text
saved_in  = 100 × (1 − k × R − 0.025)      R = r (sum of r on escalation)
saved_out = 100 × (1 − r × f × s)
```

Trivial question answered by the router itself (no tier call):

```text
saved_in  = 100 × (1 − 0.025) = 97.5
saved_out = 100 × (1 − 0.025 × 0.6 × s)
```

The same formulas apply to a direct eco explanation: the router does not send
a second prompt to a tier. If the direct attempt escalates, use the normal
formula with only the delegated tier's ratio in `R`; the `0.025` router
overhead already accounts for the initial attempt.

Rounding: nearest whole percent, written with `~`. Negative values mean the
run cost **more** than the baseline estimate (for example `smart` at `high`)
and are shown as `~-60%`, not hidden.

### Derivation

Savings are price-weighted. With `n` tokens and price `p`:

```text
saved = 1 − (n_actual × p_actual) / (n_baseline × p_baseline)
```

- **Input:** the baseline sends `n` tokens at the Opus price. The router path
  sends `k × n` tokens at the tier price, plus `n` tokens at the Haiku price
  (the router's own read). Dividing by `n × p_baseline` gives `k × r + 0.025`.
- **Output:** the baseline writes `o_base` tokens at the Opus price. The tier
  writes `o_actual = o_base × (f ÷ f_base) × s` tokens at its own price, with
  `f_base = 1.0` (medium). So `o_actual × p_tier ÷ (o_base × p_base) = r × f × s`.
  The output token count cancels out, so no token estimate is needed.

## 4. How each lever contributes

| Lever | Where it shows up |
|---|---|
| Choosing a cheaper model | `r` (largest effect, both input and output) |
| Choosing a lower effort | `f` (output only: fewer thinking and answer tokens) |
| Leaner prompt (STE rewrite) | `k` (input) |
| Leaner reply (STE reply style) | `s` (output) |
| Router overhead | the `0.025` term (input), reduces the saving |
| Escalation | larger `R` (input), final tier's `r` (output) |

## 5. Lookup tables (STE off, `k = 1`)

Output saved, `saved_out = 100 × (1 − r × f)`:

| Tier | low | medium | high |
|---|---|---|---|
| eco | 98.5 | 97.5 | 96.0 |
| balanced | 70.0 | 50.0 | 20.0 |
| smart | 40.0 | 0.0 | -60.0 |

Input saved, `saved_in = 100 × (1 − r − 0.025)`:

| Tier | saved_in |
|---|---|
| eco | 95.0 |
| balanced | 47.5 |
| smart | -2.5 |
| router (trivial) | 97.5 |

With STE on, multiply the `r × f` term by 0.85 for output, and replace `1` with
`k` for input.

## 6. Worked examples

| Case | Computation | Shown |
|---|---|---|
| eco, medium, STE off | in `1−.025−.025`=95.0; out `1−.025×1`=97.5 | `~95% in / ~98% out` |
| eco, medium, STE on, `k`=0.8 | in `1−.8×.025−.025`=95.5; out `1−.025×.85`=97.9 | `~96% in / ~98% out` |
| balanced, medium, STE off | in 47.5; out 50.0 | `~48% in / ~50% out` |
| balanced, medium, STE on, `k`=0.8 | in `1−.8×.5−.025`=57.5; out `1−.5×.85`=57.5 | `~58% in / ~58% out` |
| smart, high, STE off | in -2.5; out `1−1×1.6`=-60 | `~-3% in / ~-60% out` |
| eco → balanced (escalated), medium | R=.525: in `1−.525−.025`=45.0; out 50.0 | `~45% in / ~50% out` |
| trivial (router, low), STE off | in 97.5; out `1−.025×.6`=98.5 | `~98% in / ~99% out` |
| direct eco (router, low), STE off | in 97.5; out `1−.025×.6`=98.5 | `~98% in / ~99% out` |

**Dollar check** (1,000-token prompt, 800-token reply, balanced, medium, STE off):

- Baseline (Opus 5.5): 1,000 × $4 / 1M + 800 × $20 / 1M = $0.0040 + $0.0160 = **$0.0200**
- Router path: 1,000 × $2 / 1M + 1,000 × $0.10 / 1M (router) + 800 × $10 / 1M = $0.0020 + $0.0001 + $0.0080 = **$0.0101**
- Input: `0.0021 ÷ 0.0040` = 52.5% of baseline, so 47.5% saved. ✓
- Output: `0.0080 ÷ 0.0160` = 50% of baseline, so 50% saved. ✓
- Total: about 49.5% cheaper.

## 7. Assumptions (and how sure we are)

| # | Assumption | Confidence |
|---|---|---|
| A1 | Prices are the Anthropic list prices above, with no caching, batch or fast-mode discounts or premiums | High |
| A2 | At the same effort, tiers write about the same number of tokens for the same answer. Smaller models may be wordier or terser in practice | Medium |
| A3 | Effort factors (`low` 0.6, `medium` 1.0, `high` 1.6) are **my estimates.** Anthropic documents that effort changes thinking depth and token spend but publishes no fixed ratios | Low |
| A4 | STE shortens replies by 15% (`s` = 0.85) | Low |
| A5 | `k` for STE is the router's own estimate of the rewritten size, not a measured token count | Low |
| A6 | Only the user's prompt and the reply are compared. Fixed context that both paths share (system prompt, CLAUDE.md, tool definitions, conversation history) is excluded. The router's own system prompt (about 1.5K tokens) is **not** counted either, so real savings on very short prompts are lower than shown | Medium |
| A7 | Thinking tokens are billed as output and are covered by `f` | Medium |
| A8 | Quality is assumed equal across the routed tier and the baseline. The figures say nothing about answer quality | By design |
| A9 | Copilot uses the same price ratios by tier position (no official prices) | Low |
| A10 | The `off` command routes everything to balanced and makes no routing decision, so no savings segment is shown | By design |

## 8. Changing the baseline

The baseline is the single biggest lever. To compare against another setup,
recompute `r` as `price_tier ÷ price_baseline` and `f` against the baseline's
effort. Examples:

- Baseline Sonnet 5.5 at `high`: `r` becomes 0.05 (eco), 1.0 (balanced), 2.0
  (smart). Eco shows large savings, balanced shows only the effort saving, and
  smart shows a loss.
- Baseline = the `smart` tier's default (Opus 5.5, medium): same as this document.

## 9. Known limits

- Estimates only. For billing-grade numbers, read the `usage` fields of the
  API response or `/cost` in Claude Code.
- The Haiku router is a low-effort model doing arithmetic. Figures can be off
  by a few points. The formulas are simple on purpose.
- Router and tier outputs add a routing line of about 25 tokens, which is ignored.
