#!/usr/bin/env bash
# End-to-end smoke: build wheels for suite + telemetry + compact + library + shield + estimate and stage
# router bundles into a bundle directory, install `prompt-suite` via `pip install` into a venv,
# then run `install --from`, `init --apply`, `on`, `status --json`, `doctor`, `off`,
# and `uninstall --purge --yes` inside a clean HOME.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
repo_root="$(cd "$here/../.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

export HOME="$tmp/home" XDG_DATA_HOME="$tmp/home/.local/share"
unset PROMPT_SUITE_HOME PROMPT_TELEMETRY_HOME PROMPT_COMPACT_HOME PROMPT_LIBRARY_HOME PROMPT_SHIELD_HOME PROMPT_ESTIMATE_HOME CLAUDE_CONFIG_DIR COPILOT_HOME
mkdir -p "$HOME"

ver="$(tr -d '[:space:]' < "$repo_root/VERSION")"
bundle="$tmp/prompt-suite-$ver"
mkdir -p "$bundle"

for mod in suite telemetry compact library shield estimate; do
  uv build --wheel --out-dir "$bundle" "$repo_root/tools/$mod" >/dev/null
done

claude_router="$bundle/prompt-router-claude-$ver"
mkdir -p "$claude_router/.claude-plugin"
cp "$repo_root/tools/router/.claude-plugin/plugin.json" "$claude_router/.claude-plugin/"
cp -r "$repo_root/tools/router/agents" "$repo_root/tools/router/skills" \
  "$repo_root/tools/router/strategies" "$repo_root/tools/router/calculation_details.md" \
  "$repo_root/tools/router/settings.json" "$claude_router/"

copilot_router="$bundle/prompt-router-copilot-$ver"
mkdir -p "$copilot_router"
cp -r "$repo_root/tools/router/plugin.json" "$repo_root/tools/router/calculation_details.md" \
  "$repo_root/tools/router/com.github.copilot" "$repo_root/tools/router/skills" \
  "$repo_root/tools/router/strategies" "$copilot_router/"

# One venv, wheels only: the suite installs the other tools into this same interpreter,
# so hooks can call `<python> -m prompt_<tool>`; no console-script launchers are created.
python3 -m venv "$tmp/venv"
PY="$tmp/venv/bin/python"
"$PY" -m pip install -q "$bundle"/prompt_suite-*.whl
python() { "$PY" "$@"; }
python3() { "$PY" "$@"; }

ver_out="$(python -m prompt_suite --version)"
grep -q "^prompt-suite $ver" <<<"$ver_out"
info_out="$(python -m prompt_suite --info --json)"
grep -q '"suite_home"' <<<"$info_out"

python -m prompt_suite install --from "$bundle" --installer pip >/dev/null
if ls "$tmp/venv/bin" | grep -q '^prompt-'; then echo "console scripts were installed" >&2; exit 1; fi
python -c "import prompt_telemetry"
python -c "import prompt_compact"
python -c "import prompt_library"
python -c "import prompt_shield"
python -c "import prompt_estimate"
test -f "$XDG_DATA_HOME/prompt-suite/router/claude/.claude-plugin/plugin.json"
test -f "$XDG_DATA_HOME/prompt-suite/router/copilot/plugin.json"

python -m prompt_suite init --apply >/dev/null
test -f "$HOME/.claude/settings.json"
test -f "$HOME/.claude/skills/pl-code-review/SKILL.md"
test -f "$HOME/.copilot/prompts/pl-code-review.prompt.md"

# Recording, compaction, shield, and estimate remain off after init --apply
status_before="$(python -m prompt_suite status --json)"
grep -q '"enabled": false' <<<"$status_before"

python -m prompt_suite on >/dev/null
status_after="$(python -m prompt_suite status --json)"
grep -q '"enabled": true' <<<"$status_after"
python -m prompt_suite doctor --strict >/dev/null

# Mission Control snapshot and JSON output
dash_json="$(python -m prompt_suite control --json --days 7)"
grep -q '"effective_reduction_pct"' <<<"$dash_json"
grep -q '"shield_events"' <<<"$dash_json"
grep -q '"estimates"' <<<"$dash_json"
python -m prompt_suite control --snapshot "$tmp/suite-dash.html" >/dev/null
test -f "$tmp/suite-dash.html"
grep -q '<title>PromptSuite Mission Control</title>' "$tmp/suite-dash.html"
grep -q 'Shield guardrails' "$tmp/suite-dash.html"
grep -q 'Estimate accuracy' "$tmp/suite-dash.html"

python -m prompt_suite off >/dev/null
python -m prompt_suite uninstall --purge --yes >/dev/null

test ! -e "$XDG_DATA_HOME/prompt-suite"
test ! -e "$XDG_DATA_HOME/prompt-telemetry"
test ! -e "$XDG_DATA_HOME/prompt-compact"
test ! -e "$XDG_DATA_HOME/prompt-library"
test ! -e "$XDG_DATA_HOME/prompt-shield"
test ! -e "$XDG_DATA_HOME/prompt-estimate"
test ! -e "$HOME/.claude/skills/pl-code-review/SKILL.md"
echo "e2e OK"
