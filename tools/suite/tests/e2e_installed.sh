#!/usr/bin/env bash
# End-to-end smoke: build wheels for suite + telemetry + compact + library + shield + estimate + flightlog
# into a bundle directory, install `promptsuite` via `pip install` into a venv,
# then run `install --from`, `init --apply`, `on`, `status --json`, `doctor`, `off`,
# and `uninstall --purge --yes` inside a clean HOME.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
repo_root="$(cd "$here/../.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

export HOME="$tmp/home" XDG_DATA_HOME="$tmp/home/.local/share"
unset PROMPTSUITE_HOME PROMPTSUITE_TELEMETRY_HOME PROMPTSUITE_COMPACT_HOME PROMPTSUITE_LIBRARY_HOME PROMPTSUITE_SHIELD_HOME PROMPTSUITE_ESTIMATE_HOME PROMPTSUITE_FLIGHTLOG_HOME CLAUDE_CONFIG_DIR COPILOT_HOME
mkdir -p "$HOME"

ver="$(tr -d '[:space:]' < "$repo_root/VERSION")"
bundle="$tmp/promptsuite-$ver"
mkdir -p "$bundle"

for mod in suite telemetry compact library shield estimate flightlog; do
  uv build --wheel --out-dir "$bundle" "$repo_root/tools/$mod" >/dev/null
done

# One venv, wheels only: the suite installs the other tools into this same interpreter,
# so hooks can call `<python> -m promptsuite_<tool>`; no console-script launchers are created.
python3 -m venv "$tmp/venv"
PY="$tmp/venv/bin/python"
"$PY" -m pip install -q "$bundle"/promptsuite-*.whl
python() { "$PY" "$@"; }
python3() { "$PY" "$@"; }

ver_out="$(python -m promptsuite --version)"
grep -q "^promptsuite $ver" <<<"$ver_out"
info_out="$(python -m promptsuite --info --json)"
grep -q '"suite_home"' <<<"$info_out"

python -m promptsuite install --from "$bundle" --installer pip >/dev/null
if ls "$tmp/venv/bin" | grep -q '^promptsuite'; then echo "console scripts were installed" >&2; exit 1; fi
python -c "import promptsuite_telemetry"
python -c "import promptsuite_compact"
python -c "import promptsuite_library"
python -c "import promptsuite_shield"
python -c "import promptsuite_estimate"
python -c "import promptsuite_flightlog"

python -m promptsuite init --apply >/dev/null
test -f "$HOME/.claude/settings.json"
test -f "$HOME/.claude/skills/pl-code-review/SKILL.md"
test -f "$HOME/.copilot/prompts/pl-code-review.prompt.md"

# Recording, compaction, shield, estimate, and flightlog remain off after init --apply
status_before="$(python -m promptsuite status --json)"
grep -q '"enabled": false' <<<"$status_before"

python -m promptsuite on >/dev/null
status_after="$(python -m promptsuite status --json)"
grep -q '"enabled": true' <<<"$status_after"
python -m promptsuite doctor --strict >/dev/null

# Mission Control snapshot and JSON output
dash_json="$(python -m promptsuite control --json --days 7)"
grep -q '"effective_reduction_pct"' <<<"$dash_json"
grep -q '"shield_events"' <<<"$dash_json"
grep -q '"estimates"' <<<"$dash_json"
grep -q '"flightlog_events"' <<<"$dash_json"
python -m promptsuite control --snapshot "$tmp/suite-dash.html" >/dev/null
test -f "$tmp/suite-dash.html"
grep -q '<title>PromptSuite Mission Control</title>' "$tmp/suite-dash.html"
grep -q 'Shield guardrails' "$tmp/suite-dash.html"
grep -q 'Estimate accuracy' "$tmp/suite-dash.html"
grep -q 'Flightlog' "$tmp/suite-dash.html"

python -m promptsuite off >/dev/null
python -m promptsuite uninstall --purge --yes >/dev/null

test ! -e "$XDG_DATA_HOME/promptsuite"
test ! -e "$XDG_DATA_HOME/promptsuite-telemetry"
test ! -e "$XDG_DATA_HOME/promptsuite-compact"
test ! -e "$XDG_DATA_HOME/promptsuite-library"
test ! -e "$XDG_DATA_HOME/promptsuite-shield"
test ! -e "$XDG_DATA_HOME/promptsuite-estimate"
test ! -e "$XDG_DATA_HOME/promptsuite-flightlog"
test ! -e "$HOME/.claude/skills/pl-code-review/SKILL.md"
echo "e2e OK"
