---
name: balanced
description: Run a task directly on the Prompt Router balanced tier, skipping classification.
argument-hint: <task>
disable-model-invocation: true
context: fork
agent: prompt-router:tier-balanced
---

Complete this task: $ARGUMENTS

(If this host cannot fork to an agent, hand the task to the `tier-balanced` agent.)
