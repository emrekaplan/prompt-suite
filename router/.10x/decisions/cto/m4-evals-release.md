# CTO — m4-evals-release

## Verdict: build (small, high leverage)
- Routing quality is the product. Today it rests on one manual 20-prompt check (18/20). No regression signal exists.
- Evals are the baseline the STE feature (v1.1) needs to prove it does not change routing.

## Build vs buy
- **Use** Claude Code's built-in `claude plugin eval` (2.1.312). No custom harness: the plugin stays Markdown + YAML + JSON.
- Spike (2026-10-28): one case ran in 21 s for ~$0.03; router read the real `strategies/balanced.md` and delegated via `Agent`.

## Cost envelope
- Full suite ≈ 100 cases × 3 runs ≈ 300 runs. Estimate **$10–25 per full pass** (smart-tier cases cost more). Use `--max-cost-usd` as a ceiling.
- Not on every push. Manual / pre-release only.

## Release
- Target version **1.0.0** once gates pass (both manifests). Copilot live routing stays a documented known gap.
