# PM — ste-style

## Users
- **Plugin user:** wants clearer, shorter replies, and prompts the model reads without ambiguity.
- **Maintainer:** wants it off by default and provably harmless to routing.

## User stories
1. As a user, I run `/prompt-router:ste on` and replies in this session use short active sentences, one instruction each.
2. As a user, I set the plugin option `ste` to `on` to get it in every session.
3. As a strategy author, I add `- **STE:** on` under `## Writing style` so a strategy carries it.
4. As a user, I see ` · STE` in the routing line when it is active.
5. As a user, my code, paths, commands, error text and numbers are never altered.

## Success criteria
- Tier and tier+effort agreement with STE on equal the M4 gates (≥ 0.85 / ≥ 0.80, under-routing ≤ 0.05).
- 100% of protected strings appear verbatim in the delegation prompt (eval cases).
- Precedence is session > option > strategy > off, each checked by a case.
- Replies: active voice, instructions ≤ 20 words, descriptions ≤ 25 words (LLM grader, report-only in v1.1).

## Scope
- In: rewrite delegation prompt, reply instruction, STE-style trivial answers, `ste` skill, `userConfig.ste`, optional strategy section, routing-line marker, docs, evals.
- Out: certified STE vocabulary, rewriting files the agent writes (docs, comments, commits), direct tier skills (`/prompt-router:eco|balanced|smart`), translation, Copilot plugin option (closed schema).
