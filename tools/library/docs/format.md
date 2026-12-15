# Template Format, Sync Mapping, and Lint Rules

## Template format

Each template is a plain `.md` file with a YAML-subset frontmatter block:

```markdown
---
id: code-review
title: Focused Code Review
description: Review a diff for bugs, security risks, and missing tests
tags: [review, quality]
version: 1
vars:
  focus:
    default: "correctness and security"
    description: "Review focus areas"
  target:
    required: true
    description: "Diff or file paths to review"
  context:
    description: "Optional background"
---
Review the following changes with focus on {{focus}}.

{{#if context}}
Context:
{{context}}
{{/if}}

{{target}}
```

## Declarative syntax

- `{{name}}`: substitutes the value of `name`. Fails with exit code `2` if missing and no default exists.
- `{{name|default value}}`: substitutes `default value` when `name` is not supplied.
- `{{#if name}}...{{/if}}`: includes the inner text only when `name` resolves to a non-empty string.
- **No code execution or implicit file reads:** file contents are injected only when explicitly passed via CLI `--var-file name=path` or piped stdin.

## Host sync formats

- **Claude Code (`~/.claude/skills/<prefix><id>/SKILL.md` or `.claude/skills/...`):**
  Generates YAML frontmatter (`name`, `description`), a `<!-- managed-by: promptsuite-library ... -->` marker, an input list tied to `$ARGUMENTS`, and the template body.
- **GitHub Copilot (`~/.copilot/prompts/<prefix><id>.prompt.md` or `.github/prompts/...`):**
  Generates YAML frontmatter (`description`), the managed marker, and translates `{{var}}` placeholders into native `${input:var:description}` prompts.
- **Collision safety:** any existing file without `<!-- managed-by: promptsuite-library ... -->` is skipped with a warning unless `--force` is passed. `sync --prune` and `unsync` remove only managed files.

## Lint checks (`python -m promptsuite_library lint`)

| Code | Severity | Meaning |
|---|---|---|
| `parse` | error | Invalid frontmatter fence, key/value syntax, ID, or version |
| `empty-body` | error | Template body has no non-whitespace content |
| `syntax` | error | Unbalanced `{{#if}}`/`{{/if}}` or invalid variable identifier |
| `missing-description` | warning | Frontmatter lacks `description` (needed for host slash commands) |
| `undeclared-var` | warning | Variable referenced in body is not listed under frontmatter `vars:` |
| `unused-var` | warning | Variable declared in frontmatter `vars:` is never referenced in body |
| `token-budget` | warning | Estimated body token count exceeds `--max-tokens` |
