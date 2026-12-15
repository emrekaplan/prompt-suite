# Filters, Presets, and Safety Rules

## Command allowlist (`PreToolUse`)

PromptSuite Compact rewrites a shell command only when:

1. Compaction is enabled (`python -m promptsuite_compact on`) and `PROMPTSUITE_COMPACT` is not set to `0`/`off`/`false`.
2. The command has no pipes (`|`), redirects (`>`, `<`), heredocs (`<<`), subshells (`$(...)`, `` `...` ``, `(...)`), semicolons (`;`), `||`, backgrounding (`&`), or newlines.
3. Optional prefixes are limited to one leading `cd <dir> &&` and/or simple `VAR=val` assignments.
4. The command matches the allowlist and is not listed in `disabled_commands`:

| Family | Commands | What is compacted |
|---|---|---|
| `git` | `git status`, `git diff`, `git log` | Strips `(use "git ...")` hints; omits lockfile diffs and extra context lines; condenses verbose multi-line `git log` blocks into one-line summaries. Interactive flags (`-p`, `-i`) are skipped. |
| `tests` | `pytest`, `python -m pytest`, `python -m unittest`, `jest`, `vitest`, `npm\|pnpm\|yarn test`, `go test`, `cargo test` | Strips test-runner banners, progress dots, and passing-test lines while preserving all failure tracebacks and summaries. |
| `search` | `rg`, `grep`, `ls`, `find` | Groups `path:line:match` hits by file (capping noisy files), compacts `ls -l` columns, trims long listings. `find -exec`/`-delete` is never rewritten. |
| `lint` | `ruff`, `mypy`, `eslint`, `tsc` | Deduplicates repeated diagnostics and strips generic help/URL footers while keeping every `file:line:code:message`. |
| `build` | `cargo build\|clippy\|check`, `npm\|pnpm\|yarn build` | Collapses `Compiling`/`Downloading`/`Fresh` chatter while preserving warnings, errors, and summaries. |
| `generic` | Any explicit `python -m promptsuite_compact run -- <cmd>` | Strips ANSI escapes, collapses `\r` progress lines, folds 3+ identical consecutive lines, collapses blank lines, and applies head+tail truncation at `max_lines`. |

## Prompt & pasted-blob presets

| Preset | Blobs (stack traces, logs, diffs, JSON) | Whitespace / ANSI / duplicates | Prose edits |
|---|---|---|---|
| `safe` | Compacted | Normalized | **None** |
| `balanced` (default) | Compacted | Normalized | Strips leading politeness/filler and shortens conservative verbose phrases (`in order to` -> `to`, `take a look at` -> `inspect`, etc.) |
| `aggressive` | Compacted with tighter caps; drops `DEBUG`/`TRACE` log lines | Normalized | Adds hedge/sign-off trimming (`basically`, `actually`, `thanks in advance`) |

### Protected regions

The following spans are never altered by prose rules in any preset:

- Fenced source code blocks (` ```python ... ``` `, etc.)
- Inline code spans (`` `...` ``)
- URLs (`http://...`, `https://...`)
- Double- and single-quoted strings
- File paths (`./...`, `/...`, `src/foo.py`)
- CLI flags (`-q`, `--dry-run`)
