# Senior Engineer — m4-evals-release

## Approach per task
- **T1:** `jq` over `aggregate-result.json`: flatten `.cases[].arms.with[]` runs that have graders, group grader results by `name`, rate = passed/total. Under-routing = failed `no-under-route` ÷ all graded runs.
- **T2:** Pick unambiguous prompts per rule (e.g. eco: rename, explain, shell one-liner; balanced: tests for one function; smart: multi-file refactor, design). Run `--tag smoke -j 4`. Check traces for escalations caused by the empty workspace.
- **T3:** Cover each balanced rule clause at least twice (design, security, multi-file, unclear bug, perf; explain, rename, format, docs, single-step, shell; one-two file code, tests, small diff review). Router: greetings, definitions, flag meanings.
- **T4:** Misses → classify: label wrong (fix label only if the rule text clearly says otherwise), router wrong, strategy ambiguous. Strategy edits must be mirrored in the router's built-in rules (both hosts).
- **T5:** `workflow_dispatch` input `tag` (default empty = all); install pinned Claude Code; run with `--trust-plugin --ablation none --no-publish --threshold 0 --json results.json --max-cost-usd`; `jq` gate step; upload `results.json` artifact.
- **T6:** Checklist items: display table vs `model:` (both hosts); built-in rules vs `strategies/balanced.md`; versions match in both manifests; `claude plugin validate --strict`.

## Tricky parts
- `--threshold 0` so per-case scores don't fail CI; the `jq` gate decides.
- Regex on `·`/`→` (UTF-8) — verified in the spike (`↳ \S+ → balanced · ` matched).
- Trivial labels: router answers must show `no-delegation`.
