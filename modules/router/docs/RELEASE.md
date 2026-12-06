# Release checklist

Run this list before merging a release-worthy change to `main`. Each item is a manual check unless it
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
- [ ] Use Conventional Commits (`feat:`, `fix:`, `feat!:`) in the pull request,
      or bump the root `VERSION` above the last tag to choose the version.
- [ ] Merge to `main`. The `CI` workflow validates, then tags the merge commit
      `v<suite-version>` and releases it; no manual tag.

After validation, the `release` job calls the `Release Prompt Suite` workflow. It publishes one GitHub
Release, "Prompt Suite <version>", with a `prompt-suite-<version>.zip` containing
both router host packages and the telemetry wheel and sdist, plus the telemetry
package, separate `.zip` and `.tar.gz` router archives for Claude Code and
GitHub Copilot, and `SHA256SUMS`. GitHub also stores build-provenance
attestations for each install asset and the checksum file. Each standalone router archive contains only that host's install files, shared `skills/` and `strategies/`, and
`calculation_details.md` (which the router references). Claude archives include
`.claude-plugin/plugin.json`, `agents/` and `settings.json` (which makes the
router the default agent); Copilot archives include
`plugin.json` and `com.github.copilot/`. Neither includes tests, evals, docs or
`.10x/`. The workflow stamps the release version into both manifests in the build and
fails if any suite or tool version then disagrees. Changelog sections for the
version are optional: the notes always list the commits since the last release. It also
fails if the complete seven-asset install set is missing, empty or fails its
SHA-256 check. Pull requests that touch versioned or release files perform the same build and
validation, but upload a dry-run workflow artifact instead of publishing a
release or attestations.

Verify the release before installation:

```bash
gh release download v<version> --repo emrekaplan/prompt_suite
sha256sum --check SHA256SUMS
gh attestation verify prompt-router-claude-<version>.zip \
  --repo emrekaplan/prompt_suite \
  --signer-workflow github.com/emrekaplan/prompt_suite/.github/workflows/release.yml
```

Repeat the attestation command for each downloaded release file, including the
Copilot archive and `SHA256SUMS`.

Extract the matching archive and install its directory:

```bash
claude --plugin-dir /path/to/prompt-router-claude-<version>
copilot --plugin-dir /path/to/prompt-router-copilot-<version>
```
