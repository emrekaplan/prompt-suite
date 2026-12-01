# Prompt Telemetry

Python 3.11+, stdlib only. Nothing listens on a port and nothing leaves the machine.

## About

**Prompt Telemetry** (CLI: `prompt_telemetry`) is a local-first telemetry tool for AI coding assistants. It records usage for each prompt you send to Claude Code or GitHub Copilot (CLI and VS Code Chat) in a single SQLite database. This lets you see where tokens, spend, and time go without a hosted service.

- **Collection:** Claude Code hooks and Copilot OpenTelemetry file exports feed one shared schema.
- **Per-prompt metrics:** tokens (input, output, cached), estimated USD cost, latency, model, repo, and tool-call count.
- **Reporting:** built-in `stats` and `tail` commands summarise usage, while `dashboard` generates a self-contained local HTML report.
- **Privacy:** no network listeners and no uploads. Prompt previews are redacted and truncated, and capture can be turned off so only a hash is stored.
- **Lightweight:** Python 3.11+, standard library only.

## Install

```sh
uv tool install .            # or: pip install .
prompt_telemetry init             # creates the DB (WAL, 0600) and prints the config snippets
```

`init` never edits your settings or shell profile; paste the printed snippets yourself.

- **Claude Code:** add the hooks to `~/.claude/settings.json` (user level, not the repo's).
- **Copilot CLI:** `export COPILOT_OTEL_FILE_EXPORTER_PATH=~/.local/share/prompt_telemetry/otel/copilot-cli.jsonl`; optionally add `~/.copilot/hooks/prompt_telemetry.json` for prompt previews.
- **VS Code Copilot Chat:** set `github.copilot.chat.otel.{enabled,exporterType,outfile}`.
- Keep OTel content capture off.

## Commands

| Command | Purpose |
| --- | --- |
| `prompt_telemetry init [--claude] [--copilot]` | Create DB, load `prices.csv`, print config |
| `prompt_telemetry hook claude\|copilot` | Hook entry points (stdin JSON; silent, always exit 0) |
| `prompt_telemetry import copilot [file]` | Import new OTel lines |
| `prompt_telemetry stats [--days 7] [--by day\|repo\|model\|client]` | Totals |
| `prompt_telemetry tail [-n 20]` | Last prompts |
| `prompt_telemetry waste [--days 7] [--limit 20] [--json]` | Find avoidable cache rebuilds and write-heavy prompts, with estimated cost |
| `prompt_telemetry alerts [--days 1] [--baseline-days 30] [--factor 3] [--json] [--exit-code]` | Flag prompts whose cost or tool/model-call count is far above your own p95 |
| `prompt_telemetry dashboard [--days 7] [-o path]` | Generate a local HTML dashboard |
| `prompt_telemetry rescan --all` | Reset offsets, re-parse, reprice |
| `prompt_telemetry doctor` | Check hooks, OTel files, permissions, unpriced models |
| `prompt_telemetry mcp` | MCP server over stdio: read-only queries (incl. `waste_report`, `anomaly_alerts`) plus feedback ratings |

## Waste detector and anomaly alerts

- `waste` looks for **cache rebuilds**: a main-thread call that is not the session's first, writes at least 20k tokens of cache and reads back under 20% of it. The estimate is the cache-write premium over a cache hit for those tokens (from `prices.csv`). Rebuilds after more than 5 minutes idle are usually unavoidable; the `while_live` column counts rebuilds inside the cache lifetime, which point at something invalidating the cache. `write_heavy` marks prompts with 3+ calls that wrote 50k+ cache tokens and wrote more than they read. Subagent calls are excluded from rebuild detection because they keep their own cache.
- `alerts` compares recent prompts with your own history: the p95 of `cost_usd`, `tool_call_count` and `llm_call_count` per client over the `--baseline-days` before the window (the window itself is excluded). A prompt alerts when it exceeds `--factor` x p95 and an absolute floor (USD 0.25, 25 calls). Metrics with fewer than 20 baseline prompts are skipped and listed, not guessed. `--exit-code` exits 1 when anything fires.
- Both use only stored token counts, timestamps and prices; no prompt text is read. They are heuristics, so treat the dollar figures as estimates.

## Notes

- Data dir: `$PROMPT_TELEMETRY_HOME` or `~/.local/share/prompt_telemetry`. Set `PROMPT_TELEMETRY_CAPTURE=off` (or `{"capture": "off"}` in `config.json`) to store only a prompt hash (HMAC-SHA256 keyed by a random per-install `hash_salt` file, so short prompts can't be confirmed by dictionary attack).
- Prompt previews are 200 chars, redacted before truncation. Answer text is never stored.
- USD is API-equivalent (an estimate, not your bill). Copilot's primary cost is AI units (`github.copilot.nano_aiu`).
- Copilot `input_tokens` is assumed to include cached tokens and is normalized to the uncached remainder; verify on a recorded fixture.
- Besides the five planned tables there are two helpers: `tool_calls` (dedupes tool uses for idempotent re-imports) and `otel_roots` (root-span totals for the cross-check, logged to `errors.log` on mismatch).
- `dashboard` writes a self-contained report under the local data directory by default. It has no external assets, listener, or network requests, and the file mode is `0600`.
- Dashboard tool failure rates use recorded outcomes from Copilot OTel spans and Claude `tool_result` records; older or incomplete records can remain unknown.
- The `claude-sonnet-4-x` seed row is stored as prefix `claude-sonnet-4`. Verify seed prices before relying on them.

## Tests

```sh
python -m unittest discover -s tests
```
