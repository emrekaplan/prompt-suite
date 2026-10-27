---
name: eco
description: Run a task directly on the Prompt Router eco tier, skipping classification.
argument-hint: <task>
disable-model-invocation: true
context: fork
agent: prompt-router:tier-eco
---

Complete this task: $ARGUMENTS

(If this host cannot fork to an agent, hand the task to the `tier-eco` agent.)
