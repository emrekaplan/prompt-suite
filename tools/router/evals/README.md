# Routing evals

Labeled prompts that check where the router sends each prompt under the
`balanced` strategy. They run with Claude Code's built-in
[`claude plugin eval`](https://code.claude.com/docs/en/plugin-evals)
(Claude Code 2.1.312 or later).

## Layout

```text
evals/routing/<label>/<case>/case.yaml
```

- `<label>` is the expected tier: `router`, `eco`, `balanced` or `smart`.
- Each case is one prompt plus its graders. The case name is `<label>-<case>`.
- About 12 cases also carry the `smoke` tag for a quick, cheap check.

## Run

Full suite (about 100 cases × 3 runs; roughly $10–25):

```bash
claude plugin eval . --trust-plugin --ablation none --no-publish \
  --allow-tools Edit Write --threshold 0 -j 4 --max-cost-usd 40 \
  --json evals.results.json
```

Smoke subset (about $1): add `--tag smoke`. One tier: `--tag eco`.

- `--ablation none`: without the plugin there is no routing line, so a
  no-plugin baseline means nothing and doubles the cost.
- `--threshold 0`: per-case scores don't decide pass or fail; the gates below do.
- `--allow-tools Edit Write`: lets tier agents finish edits in the temporary
  workspace instead of escalating.

## Graders

All graders are free (no judge model) and read the reply's routing line,
`↳ <strategy> → <tier> · <model> · <effort> · <reason>`.

| Grader | Passes when |
|---|---|
| `format` | The reply ends with a valid routing line |
| `one-line` | The reply has exactly one routing line |
| `tier` | The tier is the label |
| `tier-effort` | The tier, model and actual effort match the expected path |
| `no-under-route` | The tier is not lower than the label (not on `router` cases) |
| `no-escalation` | The reason has no `escalated:` prefix (diagnostic only) |
| `no-delegation` | `router` and read-only eco explanation cases: no tier agent was called |

## STE cases

`evals/ste/` checks the STE style, which is on by default (tag `ste`, 8 cases).
Most prompts start with the marker line `Prompt Router STE for this session: on`
(or `off`), which the router reads like the `/prompt-router:ste` command output.
`savings-line` has no marker and checks default-on STE along with the savings segment. They check:

- the same tier and effort as without STE;
- ` · STE · ` in the routing line (and not when off), including with no marker;
- protected strings (names, paths, ticket numbers) stay in the prompt sent to the
  tier, and filler words are gone (`tool_used` with `input_match`);
- an `llm` grader on the reply style (short, active sentences, protected text unchanged).

```bash
claude plugin eval . --trust-plugin --ablation none --no-publish \
  --allow-tools Edit Write --threshold 0 -j 4 --tag ste
```

The M4 metrics and gates below use the `router`, `eco`, `balanced` and `smart` tags only.

## Metrics and gates

```bash
jq '
  [.cases[].arms.with[] | select((.graders | length) > 0)] as $runs
  | ($runs | length) as $n
  | ([$runs[].graders[]] | group_by(.name)
     | map({key: .[0].name,
            value: {passed: (map(select(.passed)) | length), total: length}})
     | from_entries) as $g
  | {runs: $n,
     errored_runs: ([.cases[].arms.with[] | select((.graders | length) == 0)] | length),
     tier: ($g.tier.passed / $n),
     tier_effort: ($g["tier-effort"].passed / $n),
     under_routing: (($g["no-under-route"].total - $g["no-under-route"].passed) / $n),
     format: ($g.format.passed / $n),
     escalated: (($g["no-escalation"].total - $g["no-escalation"].passed) / $n)}
' evals.results.json
```

| Metric | Gate |
|---|---|
| `tier` | ≥ 0.85 |
| `tier_effort` | ≥ 0.80 |
| `under_routing` | ≤ 0.05 |

Under-routing (a prompt sent to a lower tier than its label) is tracked on its
own because it hurts quality more than over-routing hurts cost.
Runs that ended on an API error have no grader results; they are counted in
`errored_runs` and left out of the rates.

## Adding a case

1. Copy a case folder in the right `<label>` folder and rename it.
2. Set `name: <label>-<folder>` and `tags: [<label>]`.
3. Write the prompt the way a user would. Put any code in the prompt itself:
   each run starts in an empty folder.
4. Set the label to the tier the first matching rule in
   `strategies/balanced.md` gives. A prompt that needs no tools, files or
   multi-step reasoning is `router`. Direct eco explanations use the `eco`
   label and low effort. Leave out prompts where two rules could both match.
5. Update the graders for the label: change `tier`, `tier-effort` and
   `no-under-route` (see any case with the same label).

## Limits

- Only the `balanced` strategy is covered: a path target can't set the
  plugin's `strategy` option.
- The graders check the final tier. A correct first choice followed by an
  escalation counts as a miss; `no-escalation` shows how often that happens.

## Savings case

`evals/ste/savings-line` (tags `ste`, `savings`, `eco`) has no marker and checks
default-on STE routing/marker (`→ eco · ... · STE · `) along with the trailing
` · saved ~<in>% in / ~<out>% out tokens (est.)` segment, verifying that an eco
rename (one tier call, medium effort, STE on by default) shows about -50% to
-100% input and 15% output token savings (`calculation_details.md`). It checks
the format and the range, not the exact arithmetic.
