#!/usr/bin/env bash
# End-to-end smoke: build the wheel (verifying builtins package-data), `uv tool install`
# into a clean HOME, then run list, render, new, fork, lint, export/import, sync/unsync, uninstall.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" XDG_DATA_HOME="$tmp/home/.local/share"
unset PROMPT_LIBRARY_HOME CLAUDE_CONFIG_DIR COPILOT_HOME
mkdir -p "$HOME/proj"
uv build --wheel --out-dir "$tmp/dist" "$here" >/dev/null
export UV_TOOL_DIR="$tmp/tools" UV_TOOL_BIN_DIR="$tmp/bin"
uv tool install "$tmp"/dist/*.whl >/dev/null
export PATH="$tmp/bin:$PATH"
command -v prompt-library

# Built-in pack loads cleanly from the installed wheel and passes strict lint
list_out="$(prompt-library list)"
grep -q 'code-review' <<<"$list_out"
grep -q 'security-audit' <<<"$list_out"
prompt-library lint --strict

# Render with --var and piped stdin auto-binding
out="$(printf 'diff --git a/x.py b/x.py\n+print(1)\n' | prompt-library render commit-msg --var scope=library)"
grep -q 'Preferred scope: library' <<<"$out"
grep -q '+print(1)' <<<"$out"

# Author, fork, export/import offline bundle
prompt-library new my-check --tags review,ci >/dev/null
prompt-library fork code-review --as team-review >/dev/null
prompt-library export "$tmp/pack.tar.gz"
rm -rf "$XDG_DATA_HOME/prompt-library/templates"
imp_out="$(prompt-library import "$tmp/pack.tar.gz")"
grep -q 'Imported 2 template(s)' <<<"$imp_out"

# Sync to Claude Code skills and Copilot prompts, protecting hand-authored files
mkdir -p "$HOME/.claude/skills/pl-my-check"
echo "my custom unmanaged skill" > "$HOME/.claude/skills/pl-my-check/SKILL.md"
sync_out="$(prompt-library sync --apply 2>&1)"
grep -q 'skipped unmanaged' <<<"$sync_out"
grep -q 'my custom unmanaged skill' "$HOME/.claude/skills/pl-my-check/SKILL.md"
test -f "$HOME/.claude/skills/pl-code-review/SKILL.md"
test -f "$HOME/.copilot/prompts/pl-code-review.prompt.md"
grep -q 'managed-by: prompt-library' "$HOME/.claude/skills/pl-code-review/SKILL.md"
grep -q '${input:target:' "$HOME/.copilot/prompts/pl-code-review.prompt.md"

# Doctor, version, info
prompt-library doctor
ver_out="$(prompt-library --version)"
grep -q '^prompt-library [0-9]' <<<"$ver_out"
info_out="$(prompt-library --info)"
grep -q 'built-in pack:' <<<"$info_out"

# Unsync and uninstall preserve unmanaged files and remove only managed ones
prompt-library unsync >/dev/null
test ! -e "$HOME/.claude/skills/pl-code-review/SKILL.md"
test ! -e "$HOME/.copilot/prompts/pl-code-review.prompt.md"
test -f "$HOME/.claude/skills/pl-my-check/SKILL.md"

un_out="$(prompt-library uninstall --purge --yes)"
grep -q 'uv tool uninstall prompt-library' <<<"$un_out"
test ! -e "$XDG_DATA_HOME/prompt-library"
echo "e2e OK"
