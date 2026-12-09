---
id: code-review
title: Focused Code Review
description: Review a diff or file for bugs, security risks, edge cases, and missing tests
tags: [review, quality]
version: 1
vars:
  focus:
    default: "correctness, edge cases, security, and maintainability"
    description: "Review focus areas"
  target:
    required: true
    description: "Diff, file paths, or code snippet to review"
  context:
    description: "Optional background or constraints"
---
Review the following changes with focus on {{focus}}.

Report findings ordered by severity (blocker, major, minor). For each finding include:
- Exact file/line or symbol
- Concrete failure mode or risk
- Minimal recommended fix

Skip style nitpicks already handled by linters.

{{#if context}}
Context:
{{context}}
{{/if}}

Changes to review:
{{target}}
