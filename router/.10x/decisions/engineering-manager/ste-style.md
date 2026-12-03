# EM — ste-style

Tasks (each ≤ half a day), in order. Gate: ADR-002.

- [ ] **S1** `skills/ste/SKILL.md` + `userConfig.ste` in `.claude-plugin/plugin.json`.
- [ ] **S2** `docs/STRATEGY_FORMAT.md`: optional `## Writing style`; routing-line `STE` marker.
- [ ] **S3** `agents/router.md`: STE step, rules section, delegation + reply instruction, routing-line marker. Keep trivial answers STE-styled when on.
- [ ] **S4** `com.github.copilot/agents/router.agent.md`: same, no plugin option.
- [ ] **S5** Smoke evals in `evals/ste/`: marker-on prompt → routing line has ` · STE`, same tier/effort as off; protected text; precedence. Run, tune router wording (time-box 2 rounds).
- [ ] **S6** Regression: re-run M4 smoke (STE off must not change routing); full suite before release.
- [ ] **S7** README usage, PLAN §1/§11 updates, CHANGELOG 1.1.0, RELEASE list, bump manifests to 1.1.0.

## Sequencing / risks
- S1–S2 first (no behaviour). S3 is the risky one; S5 right after it to catch drift early.
- Unknown: whether the router (Haiku, low) copies protected text verbatim. Eval decides; fallback in ADR-002.
- Cost: ~$1–2 per smoke round; full suite ≈ $11 once.
