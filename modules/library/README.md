# Prompt Library

Plain-file Markdown prompt template library with declarative variable rendering, CI-friendly linting, offline bundle sharing, and native sync to Claude Code skills and GitHub Copilot prompts.

- **Zero external dependencies, zero network calls:** Python 3.13+ standard library only, runs on Linux, macOS and Windows.
- **Layered plain-file resolution (`project` > `user` > `builtin`):**
  1. **Project** (`.prompt-library/*.md` in the enclosing repository, git-diffable and shareable via PRs)
  2. **User** (`~/.local/share/prompt-library/templates/*.md`, `%LOCALAPPDATA%\prompt-library\templates` on Windows)
  3. **Built-in starter pack** (8 curated coding templates shipped in the package: `code-review`, `bug-triage`, `test-writer`, `refactor-plan`, `pr-summary`, `explain-code`, `security-audit`, `commit-msg`)
- **Declarative templates:** `{{var}}`, `{{var|default}}`, and `{{#if var}}...{{/if}}` optional blocks — never executes code or reads files from template syntax.
- **Safe native host sync:** `prompt-library sync --apply` exports templates to Claude Code skills (`~/.claude/skills/pl-<id>/SKILL.md` or `.claude/skills/...`) and GitHub Copilot prompts (`~/.copilot/prompts/pl-<id>.prompt.md` or `.github/prompts/...`) with `<!-- managed-by: prompt-library ... -->` markers so hand-authored files are never overwritten or deleted.
- **Independent:** does not depend on `modules/router`, `modules/telemetry`, or `modules/compact`.

## Install

```sh
uv tool install ./prompt_library-<suite-version>-py3-none-any.whl
# or from source:
uv tool install ./modules/library
# pip works too: pip install ./modules/library

prompt-library list
prompt-library sync --apply        # sync to Claude Code skills and Copilot prompts
prompt-library doctor
```

## Quick start

```sh
# Discover and inspect templates
prompt-library list
prompt-library list --tag review
prompt-library search "root cause"
prompt-library show code-review

# Render with --var, --var-file, piped stdin, or copy to clipboard (--clip)
git diff | prompt-library render code-review --var focus="security and races"
prompt-library render pr-summary --var-file diff=branch.patch --var issue=#42 --clip
prompt-library render commit-msg --stdin-var diff < staged.diff

# Author, fork, and validate (CI-friendly)
prompt-library new release-notes --scope project --tags docs,release
prompt-library fork code-review --as team-review --scope project
prompt-library lint --strict --max-tokens 400

# Offline sharing (.tar.gz archive or folder)
prompt-library export ./team-prompts.tar.gz --scope user
prompt-library import ./team-prompts.tar.gz --scope project

# Native Claude Code & Copilot sync (dry run by default; --apply writes)
prompt-library sync                           # preview
prompt-library sync --apply                   # write pl-<id> skills & prompt files
prompt-library sync --apply --target project  # write into .claude/skills/ and .github/prompts/
prompt-library sync --apply --prune           # remove stale managed files
prompt-library unsync                         # remove all managed files (keeps user files)
```

See [docs/format.md](docs/format.md) for template frontmatter syntax, variable rules, sync mappings, and lint checks.

## Configuration

```sh
prompt-library config show
prompt-library config prefix ""          # remove default "pl-" prefix
prompt-library config builtins off       # exclude built-ins from default sync
```

## Uninstall

```sh
prompt-library uninstall                 # removes synced host files, keeps your templates
prompt-library uninstall --purge         # also deletes user data folder (asks for DELETE; --yes skips)
uv tool uninstall prompt-library
```
