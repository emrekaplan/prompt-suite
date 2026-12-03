# PM — m4-evals-release

## Users
- **Maintainer:** needs to know a strategy or router edit did not break routing.
- **Plugin users:** need a release with a changelog to trust and pin.

## User stories
1. As the maintainer, I run one command and get tier, tier+effort and under-routing rates for the `balanced` strategy.
2. As the maintainer, I can trigger the suite from GitHub Actions on demand.
3. As a user, I read `CHANGELOG.md` to see what each version changed.

## Success criteria (from docs/PLAN.md §9 M4)
- Tier agreement ≥ 85%.
- Tier + effort agreement ≥ 80%.
- Under-routing ≤ 5% (reported separately).
- Router display table = tier agents' `model:`; built-in rules = `strategies/balanced.md` (release checklist).

## Scope
- In: ~100 labeled prompts (~20 `router`), balanced strategy, graders, metrics doc, manual CI workflow, CHANGELOG, 1.0.0 bump.
- Out: eco/smart strategy suites, Copilot evals, STE cases (v1.1).
