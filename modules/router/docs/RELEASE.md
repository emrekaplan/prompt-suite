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
- [ ] Models and efforts come from `tiers.json` (Claude Code tiers use
      aliases such as `sonnet`, ADR-006). After editing it, run
      `node scripts/sync-tiers.js` and check `node scripts/sync-tiers.js --check`
      passes.

Quick check of the `model:` values:

```bash
grep -Hn "^model:" agents/*.md com.github.copilot/agents/*.md
```

## 2. Validation

```bash
node --test tests/*.test.js
```

```bash
claude plugin validate --strict ../..   # marketplace lives at the suite root
```

```bash
claude plugin validate --strict .claude-plugin/plugin.json
```

- [ ] Both pass, and the `Validate plugin` workflow is green on the release commit.

## 3. Evals

- [ ] Run the full suite locally per `evals/README.md`. There is no evals
      workflow: it was removed because the repository has no
      `ANTHROPIC_API_KEY` secret.
- [ ] The gates pass: tier ≥ 0.85, tier+effort ≥ 0.80, under-routing ≤ 0.05.
- [ ] The metrics and the run cost are recorded in `docs/PLAN.md` §11.

## 4. Release notes and tag

- [ ] `CHANGELOG.md` has a section for the new version with today's date.
- [ ] Set `version` in both manifests to the root `VERSION`.
- [ ] README and `docs/PLAN.md` describe the shipped behavior.
- [ ] Merge to `main`, then release the suite: bump the root `VERSION`, add a
      root `CHANGELOG.md` section, merge, and tag `v<suite-version>`.

The tag runs the `Release Prompt Suite` workflow. It publishes one GitHub
Release, "Prompt Suite <version>", with a `prompt-suite-<version>.zip` containing
both router host packages and the telemetry wheel and sdist, plus the telemetry
package and separate `.zip` and `.tar.gz` router archives for Claude Code and
GitHub Copilot. Each standalone router archive contains only that host's install files, shared `skills/` and `strategies/`, and
`calculation_details.md` (which the router references). Claude archives include
`.claude-plugin/plugin.json`, `agents/` and `settings.json` (which makes the
router the default agent); Copilot archives include
`plugin.json` and `com.github.copilot/`. Neither includes tests, evals, docs or
`.10x/`. The workflow fails if the two manifests disagree or `CHANGELOG.md` has no
section for the suite version; all suite and tool versions must match.

Extract the matching archive and install its directory:

```bash
claude --plugin-dir /path/to/prompt-router-claude-<version>
copilot --plugin-dir /path/to/prompt-router-copilot-<version>
```
