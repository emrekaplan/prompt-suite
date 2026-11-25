# Release checklist

Run this list before tagging a release. Each item is a manual check unless it
names a command.

## 1. Consistency

- [ ] The routing-line table in `agents/router.md` matches the `model:` value
      of each `agents/tier-*.md` (Claude Code).
- [ ] The routing-line table in `com.github.copilot/agents/router.agent.md`
      matches the `model:` value of each `com.github.copilot/agents/tier-*.agent.md`.
- [ ] The built-in `balanced` rules (step 5b) in both routers match the
      `## Decision rules` in `strategies/balanced.md`: same order, tiers and
      efforts.
- [ ] Both routers have the same steps 1–8 and the same "STE style" section;
      only host-specific wording differs.
- [ ] `.claude-plugin/plugin.json` and `plugin.json` have the same `version`.

Quick check of the `model:` values:

```bash
grep -Hn "^model:" agents/*.md com.github.copilot/agents/*.md
```

## 2. Validation

```bash
node --test tests/*.test.js
```

```bash
claude plugin validate --strict .
```

```bash
claude plugin validate --strict .claude-plugin/plugin.json
```

- [ ] Both pass, and the `Validate plugin` workflow is green on the release commit.

## 3. Evals

- [ ] Run the full suite locally per `evals/README.md`, or run the `Routing
      evals` workflow (Actions → Routing evals → Run workflow) with an empty
      tag. The workflow needs the `ANTHROPIC_API_KEY` repository secret; it is
      not set today, so local runs are the default.
- [ ] The gates pass: tier ≥ 0.85, tier+effort ≥ 0.80, under-routing ≤ 0.05.
- [ ] The metrics and the run cost are recorded in `docs/PLAN.md` §11.

## 4. Release notes and tag

- [ ] `CHANGELOG.md` has a section for the new version with today's date.
- [ ] Bump `version` in both manifests (semantic versioning).
- [ ] README and `docs/PLAN.md` describe the shipped behavior.
- [ ] Merge to `main`, then tag `v<version>` on the merge commit.

Pushing the tag runs the `Release` workflow. It publishes a GitHub Release with
a `.zip` and `.tar.gz` that hold only the runtime files: `.claude-plugin/`,
`agents/`, `com.github.copilot/`, `skills/`, `strategies/`, `plugin.json`,
`settings.json`, `calculation_details.md`, `README.md` and `CHANGELOG.md`.
Tests, evals, docs and `.10x/` are left out. The workflow fails if the tag does
not match the manifest versions.
