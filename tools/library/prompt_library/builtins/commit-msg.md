---
id: commit-msg
title: Conventional Commit Message
description: Draft a concise Conventional Commit subject and optional body from a staged diff
tags: [git]
version: 1
vars:
  diff:
    required: true
    description: "Staged git diff"
  scope:
    description: "Optional Conventional Commit scope (e.g. router, telemetry, compact, library)"
---
Write a Conventional Commit message for the staged diff below.

Rules:
- Format: `<type>(<scope>): <imperative summary>` (<=72 chars)
- Types: `feat`, `fix`, `docs`, `refactor`, `test`, `ci`, `chore`
- Add a brief bulleted body only when the "why" is not obvious from the subject
- Output only the commit message, with no surrounding prose

{{#if scope}}
Preferred scope: {{scope}}
{{/if}}

Staged diff:
{{diff}}
