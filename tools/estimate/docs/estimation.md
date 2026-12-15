# How estimates work

`promptsuite-estimate` is a forecast, not a meter. Everything it shows is deterministic for the same inputs and calibration.

## Input

- **Fresh input:** the prompt, `@file` mentions, `--file`/`--glob` files, and `--diff`/`--staged` text. Counted by a content-aware tokenizer that scores prose, identifiers (snake and camel case), code punctuation, JSON, numbers, whitespace, and CJK separately.
- **Cached input:** the live session fill (the latest `usage` entry in the Claude transcript) when known. Otherwise the always-on host context is used instead. The two are never added together, because session fill already includes always-on context.
- **Always-on context:** Claude: `CLAUDE.md` variants and `.claude/rules` (rules with `paths:` count only when a referenced file matches), skill and agent frontmatter. Copilot: `AGENTS.md`, `.github/copilot-instructions.md`, `.github/instructions` (`applyTo:`). MCP servers are counted from config at a fixed per-server baseline and labelled `est.`.

## Output and tool loops

The prompt is classified (`qa`, `edit`, `debug`, `review`, `refactor`, `plan`) by keywords, or set with `--profile`. Each class has a base answer size, tool-loop count, and tokens per loop; `--effort` (low to max) scales it. Without history the range is 0.5x to 2.2x of the mid value. With enough finished turns, the range comes from rolling percentiles (p20, p50, p80) of actual/predicted output.

## Calibration

`Stop` (Claude) reads actual usage from the transcript; Copilot reads OTel spans when `COPILOT_OTEL_FILE_EXPORTER_PATH` is set. Scopes (`global`, `host:*`, `repo:*`) need at least 3 turns, are shrunk toward 1.0 with weight `n / (n + 10)`, and the token factor is clamped to [0.65, 1.50]. Without OTel on Copilot, shared multipliers are used.

## Limits

- Not an exact tokenizer: expect tens of percent of drift until calibrated.
- Output and tool loops are inherently uncertain; trust the range, not the mid value.
- Turn totals describe one prompt, not a whole session.
