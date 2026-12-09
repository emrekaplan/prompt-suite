---
id: bug-triage
title: Bug Root-Cause Triage
description: Diagnose a failure from symptoms and logs, identify root cause, and propose a minimal fix
tags: [debug, triage]
version: 1
vars:
  symptom:
    required: true
    description: "Observed error, stack trace, or failing behavior"
  expected:
    description: "Expected behavior"
  scope:
    description: "Optional files, module, or recent changes to inspect first"
---
Diagnose the root cause of the issue below before editing any files.

Output:
1. Most likely root cause with concrete evidence from the codebase
2. Minimal reproduction or verification check
3. Smallest safe fix and any regression risk

Symptom / error:
{{symptom}}

{{#if expected}}
Expected behavior:
{{expected}}
{{/if}}

{{#if scope}}
Start inspecting here:
{{scope}}
{{/if}}
