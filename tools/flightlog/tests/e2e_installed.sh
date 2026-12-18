#!/usr/bin/env bash
# End-to-end smoke: build wheel, install into a clean venv (no console scripts),
# exercise init, on, hooks, mark, pin, verify, proof-only bundle + verify-bundle,
# selective disclosure, and uninstall --purge.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" XDG_DATA_HOME="$tmp/home/.local/share"
unset PROMPTSUITE_FLIGHTLOG_HOME PROMPTSUITE_FLIGHTLOG CLAUDE_CONFIG_DIR COPILOT_HOME
mkdir -p "$HOME" "$tmp/repo/.git"
uv build --wheel --out-dir "$tmp/dist" "$here" >/dev/null
python3 -m venv "$tmp/venv"
PY="$tmp/venv/bin/python"
"$PY" -m pip install -q "$tmp"/dist/*.whl
if ls "$tmp/venv/bin" | grep -q '^promptsuite'; then echo "console scripts were installed" >&2; exit 1; fi
python() { "$PY" "$@"; }

python -m promptsuite_flightlog init --apply >/dev/null
python -m promptsuite_flightlog status | grep -q 'flightlog: off'
python -m promptsuite_flightlog on >/dev/null
python -m promptsuite_flightlog doctor

git -C "$tmp/repo" init -q
git -C "$tmp/repo" config user.email test@example.com
git -C "$tmp/repo" config user.name Tester
printf 'print(1)\n' > "$tmp/repo/app.py"
git -C "$tmp/repo" add app.py
git -C "$tmp/repo" commit -q -m init

secret="AKIA""IOSFODNN7EXAMPLE"
printf '{"hook_event_name":"UserPromptSubmit","session_id":"e2e-1","cwd":"%s/repo","prompt":"use %s"}\n' "$tmp" "$secret" \
  | python -m promptsuite_flightlog hook claude
printf '{"hook_event_name":"PreToolUse","session_id":"e2e-1","cwd":"%s/repo","tool_use_id":"t1","tool_name":"Edit","tool_input":{"file_path":"app.py"}}\n' "$tmp" \
  | python -m promptsuite_flightlog hook claude
printf 'print(2)\n' > "$tmp/repo/app.py"
printf '{"hook_event_name":"PostToolUse","session_id":"e2e-1","cwd":"%s/repo","tool_use_id":"t1","tool_name":"Edit","tool_input":{"file_path":"app.py"},"tool_response":"ok"}\n' "$tmp" \
  | python -m promptsuite_flightlog hook claude
printf '{"hook_event_name":"SessionEnd","session_id":"e2e-1","cwd":"%s/repo"}\n' "$tmp" \
  | python -m promptsuite_flightlog hook claude

if grep -Rqs "$secret" "$XDG_DATA_HOME/promptsuite-flightlog"; then
  echo "raw secret leaked to disk" >&2
  exit 1
fi

python -m promptsuite_flightlog mark "E2E incident mark" --severity incident --tag inc-e2e >/dev/null
python -m promptsuite_flightlog pin e2e-1 --reason "legal hold" --tag inc-e2e >/dev/null
python -m promptsuite_flightlog verify
python -m promptsuite_flightlog bundle --flight e2e-1 --mode proof-only -o "$tmp/proof.zip" >/dev/null
python -m promptsuite_flightlog verify-bundle "$tmp/proof.zip"
python -m promptsuite_flightlog disclose 2 -o "$tmp/ev2.json" >/dev/null
python -m promptsuite_flightlog verify-disclosure "$tmp/proof.zip" "$tmp/ev2.json"

python -m promptsuite_flightlog uninstall --purge --yes >/dev/null
test ! -e "$XDG_DATA_HOME/promptsuite-flightlog"
echo "e2e OK"
