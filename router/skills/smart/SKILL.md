---
name: smart
description: Run a task directly on the Prompt Router smart tier, skipping classification.
argument-hint: <task>
disable-model-invocation: true
context: fork
agent: prompt-router:tier-smart
---

Complete this task: $ARGUMENTS

(If this host cannot fork to an agent, hand the task to the `tier-smart` agent.)
