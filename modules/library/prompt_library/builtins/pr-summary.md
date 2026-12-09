---
id: pr-summary
title: Pull Request Summary
description: Generate a concise PR description with summary, risks, and test plan from a diff or commits
tags: [git, docs]
version: 1
vars:
  diff:
    required: true
    description: "Branch diff or commit list"
  issue:
    description: "Optional issue or ticket reference"
---
Write a concise pull request description for the changes below.

Sections:
- **Summary**: 2-4 bullets stating what changed and why
- **Risk / Notes**: breaking changes, migrations, or follow-ups (omit if none)
- **Verification**: concrete commands or checks performed

{{#if issue}}
Related issue: {{issue}}
{{/if}}

Changes:
{{diff}}
