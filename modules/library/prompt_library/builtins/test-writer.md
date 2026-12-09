---
id: test-writer
title: Targeted Test Writer
description: Write focused unit and edge-case tests matching the repository's existing test style
tags: [testing, quality]
version: 1
vars:
  target:
    required: true
    description: "Function, class, file, or behavior to test"
  cases:
    description: "Optional specific edge cases or failure modes to cover"
---
Write focused, deterministic tests for {{target}} matching the repository's existing test framework and conventions.

Cover:
- Happy-path behavior
- Boundary conditions and invalid inputs
- Error/fallback paths without flaky sleeps or external network dependencies

{{#if cases}}
Explicit cases to include:
{{cases}}
{{/if}}

Run the tests after writing them and report the exact pass/fail result.
