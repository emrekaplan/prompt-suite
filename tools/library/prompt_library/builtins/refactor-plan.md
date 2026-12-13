---
id: refactor-plan
title: Safe Refactor Plan
description: Design a minimal-risk, incremental refactor plan before changing code
tags: [architecture, refactor]
version: 1
vars:
  target:
    required: true
    description: "Module, component, or code area to refactor"
  goal:
    required: true
    description: "Desired architectural outcome or problem to solve"
  constraints:
    description: "Optional compatibility, API, or performance constraints"
---
Create an incremental refactor plan for {{target}} to achieve: {{goal}}.

Do not edit files yet. Provide:
1. Current pain points and coupling boundaries
2. Small, behavior-preserving steps (each independently testable)
3. Public contracts or invariants that must stay unchanged
4. Verification strategy for each step

{{#if constraints}}
Constraints:
{{constraints}}
{{/if}}
