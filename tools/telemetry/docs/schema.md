# Schema and SQL

## SQL views

The database has stable views for your own queries, in the `sqlite3` CLI, a notebook or a BI tool, or with `python -m promptsuite_telemetry sql`:

| View | One row per |
|---|---|
| `v_prompts` | prompt, with repository, branch, `username` (who ran it; `NULL` for rows recorded before 1.2), local `day`, tokens (`total_tokens`), AI units, route and rating |
| `v_llm_calls` | model call, with repository, `day`, `status`, duration and `ai_units` |
| `v_tool_calls` | tool call, with name, status, client and repository |
| `v_daily` | local day and client: prompts, input, output, cache and total tokens, AI units, average latency, failed prompts |

```sh
python -m promptsuite_telemetry sql "SELECT repo, SUM(total_tokens) AS tokens FROM v_prompts WHERE day >= date('now', '-30 days') GROUP BY repo ORDER BY tokens DESC"
python -m promptsuite_telemetry sql "SELECT * FROM v_daily ORDER BY day DESC LIMIT 14" --format md
```

- Views version 2 omits the legacy money columns. Within a major release, columns are only ever added, never renamed or removed; removals happen only in a major release. Query the views, not the tables, whose layout can change between releases.
- Prompt previews are not in the views.
- `sql` opens the database read-only and refuses writes, `ATTACH` and `PRAGMA`.

## Stable event data

The versioned views are the supported schema contract; use them instead of relying on the tables. `prompts` records turns, `llm_calls` records model calls, and `tool_calls` records deduplicated tool uses. Tool events expose `name`, `status`, `ts`, `ended_at` and `duration_ms` when the source supplies timing; older rows can have unknown timing. Copilot and Claude call keys are stable and make re-imports idempotent.
