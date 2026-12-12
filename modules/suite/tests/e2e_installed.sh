#!/usr/bin/env bash
# End-to-end smoke: build wheels for suite + telemetry + compact + library and stage
# router bundles into a bundle directory, install `prompt-suite` via `uv tool install`,
# then run `install --from`, `init --apply`, `on`, `status --json`, `doctor`, `off`,
# and `uninstall --purge --yes` inside a clean HOME.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
repo_root="$(cd "$here/../.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

export HOME="$tmp/home" XDG_DATA_HOME="$tmp/home/.local/share"
unset PROMPT_SUITE_HOME PROMPT_TELEMETRY_HOME PROMPT_COMPACT_HOME PROMPT_LIBRARY_HOME PROMPT_SHIELD_HOME CLAUDE_CONFIG_DIR COPILOT_HOME
mkdir -p "$HOME"

ver="$(tr -d '[:space:]' < "$repo_root/VERSION")"
bundle="$tmp/prompt-suite-$ver"
mkdir -p "$bundle"

for mod in suite telemetry compact library shield; do
  uv build --wheel --out-dir "$bundle" "$repo_root/modules/$mod" >/dev/null
done

claude_router="$bundle/prompt-router-claude-$ver"
mkdir -p "$claude_router/.claude-plugin"
cp "$repo_root/modules/router/.claude-plugin/plugin.json" "$claude_router/.claude-plugin/"
cp -r "$repo_root/modules/router/agents" "$repo_root/modules/router/skills" \
  "$repo_root/modules/router/strategies" "$repo_root/modules/router/calculation_details.md" \
  "$repo_root/modules/router/settings.json" "$claude_router/"

copilot_router="$bundle/prompt-router-copilot-$ver"
mkdir -p "$copilot_router"
cp -r "$repo_root/modules/router/plugin.json" "$repo_root/modules/router/calculation_details.md" \
  "$repo_root/modules/router/com.github.copilot" "$repo_root/modules/router/skills" \
  "$repo_root/modules/router/strategies" "$copilot_router/"

export UV_TOOL_DIR="$tmp/tools" UV_TOOL_BIN_DIR="$tmp/bin"
uv tool install "$bundle"/prompt_suite-*.whl >/dev/null
export PATH="$tmp/bin:$PATH"
command -v prompt-suite

ver_out="$(prompt-suite --version)"
grep -q "^prompt-suite $ver" <<<"$ver_out"
info_out="$(prompt-suite --info --json)"
grep -q '"suite_home"' <<<"$info_out"

prompt-suite install --from "$bundle" >/dev/null
command -v prompt-telemetry
command -v prompt-compact
command -v prompt-library
command -v prompt-shield
test -f "$XDG_DATA_HOME/prompt-suite/router/claude/.claude-plugin/plugin.json"
test -f "$XDG_DATA_HOME/prompt-suite/router/copilot/plugin.json"

prompt-suite init --apply >/dev/null
test -f "$HOME/.claude/settings.json"
test -f "$HOME/.claude/skills/pl-code-review/SKILL.md"
test -f "$HOME/.copilot/prompts/pl-code-review.prompt.md"

# Recording, compaction, and shield remain off after init --apply
status_before="$(prompt-suite status --json)"
grep -q '"enabled": false' <<<"$status_before"

prompt-suite on >/dev/null
status_after="$(prompt-suite status --json)"
grep -q '"enabled": true' <<<"$status_after"
prompt-suite doctor --strict >/dev/null

# Unified dashboard snapshot and JSON output
dash_json="$(prompt-suite dashboard --json --days 7)"
grep -q '"effective_reduction_pct"' <<<"$dash_json"
grep -q '"shield_events"' <<<"$dash_json"
prompt-suite dashboard -o "$tmp/suite-dash.html" >/dev/null
test -f "$tmp/suite-dash.html"
grep -q '<title>Prompt Suite Dashboard</title>' "$tmp/suite-dash.html"
grep -q 'Shield guardrails' "$tmp/suite-dash.html"

prompt-suite off >/dev/null
prompt-suite uninstall --purge --yes >/dev/null

test ! -e "$XDG_DATA_HOME/prompt-suite"
test ! -e "$XDG_DATA_HOME/prompt-telemetry"
test ! -e "$XDG_DATA_HOME/prompt-compact"
test ! -e "$XDG_DATA_HOME/prompt-library"
test ! -e "$XDG_DATA_HOME/prompt-shield"
test ! -e "$HOME/.claude/skills/pl-code-review/SKILL.md"
echo "e2e OK"
