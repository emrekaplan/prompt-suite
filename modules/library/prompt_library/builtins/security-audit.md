---
id: security-audit
title: Focused Security Audit
description: Audit a change or module for injection, auth, secret exposure, and path/file safety
tags: [security, review]
version: 1
vars:
  target:
    required: true
    description: "File paths, module, or diff to audit"
  threat_model:
    description: "Optional trust boundaries or attacker assumptions"
---
Perform a focused security review of {{target}}.

Check specifically for:
- Untrusted input handling (command, SQL, template, or path-traversal injection)
- Authentication, authorization, and privilege/permission boundary bypasses
- Secret leakage in logs, errors, files, or environment variables
- Unsafe file permissions, temp-file races, or deserialization risks

{{#if threat_model}}
Trust boundaries / threat model:
{{threat_model}}
{{/if}}

Report only concrete, exploitable or defense-in-depth findings with exact locations and fixes.
