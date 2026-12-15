---
id: explain-code
title: Concise Code Walkthrough
description: Explain how a file, module, or symbol works with data flow and key invariants
tags: [docs, onboarding]
version: 1
vars:
  target:
    required: true
    description: "File path, module, or symbol name to explain"
  question:
    description: "Optional specific question to answer"
---
Explain how {{target}} works concisely.

Cover:
1. Responsibility and entry points
2. Data flow and key state transitions
3. Non-obvious invariants, edge cases, or coupling points

{{#if question}}
Specifically answer:
{{question}}
{{/if}}
