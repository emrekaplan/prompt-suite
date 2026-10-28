# Staff Engineer — m4-evals-release

## Conventions
- Case dir name: kebab-case summary, e.g. `rename-variable`. `name:` = `<label>-<dir>` so `--case 'eco-*'` works.
- Every case: `schema_version: "1.1"`, `tags: [<label>]`, `runs` left at default 3, `execution.max_turns: 15`, `execution.allowed_tools: [Read, Glob, Grep, Agent, Edit, Write]`.
- Prompts: realistic user phrasing; self-contained (inline small code); no skill or tier names.
- Label = the tier `strategies/balanced.md` rules assign. Ambiguous prompts are left out, not guessed.
- Regex: JavaScript syntax; escape `(`, `)`, `.`; the `·` and `→` characters are literal UTF-8.

## Cross-cutting
- Model names in graders come from the router display table: router/eco `Haiku 5.5`, balanced `Sonnet 5.5`, smart `Opus 5.5`.
- No secrets in repo; CI uses `secrets.ANTHROPIC_API_KEY`.
- `evals/results/` is git-ignored; one summarized run is recorded in PLAN §11 and `.10x/reviews/`.
