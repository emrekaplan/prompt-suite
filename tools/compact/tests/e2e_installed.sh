#!/usr/bin/env bash
# End-to-end smoke: build the wheel, `pip install` into a venv it into a clean HOME, then run
# hooks, command compaction, failure raw recovery, prompt compaction, guard, and uninstall.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" XDG_DATA_HOME="$tmp/home/.local/share"
unset PROMPT_COMPACT_HOME PROMPT_COMPACT PROMPT_COMPACT_GUARD
mkdir -p "$HOME"
uv build --wheel --out-dir "$tmp/dist" "$here" >/dev/null
# One venv, wheels only: no console-script launchers (.exe on Windows) may appear.
python3 -m venv "$tmp/venv"
PY="$tmp/venv/bin/python"
"$PY" -m pip install -q "$tmp"/dist/*.whl
if ls "$tmp/venv/bin" | grep -q '^prompt-'; then echo "console scripts were installed" >&2; exit 1; fi
python() { "$PY" "$@"; }
python3() { "$PY" "$@"; }

python -m prompt_compact init --apply >/dev/null
python -m prompt_compact on
python -m prompt_compact doctor

# Claude Code PreToolUse rewrites allowlisted command without setting permissionDecision
python3 - <<'PY'
import json, os, subprocess, sys
s = json.load(open(os.path.expanduser("~/.claude/settings.json")))
h = s["hooks"]["PreToolUse"][0]["hooks"][0]
assert os.path.isabs(h["command"]) and h["args"] == ["-m", "prompt_compact", "hook", "claude"], h
payload = json.dumps({
    "hook_event_name": "PreToolUse",
    "tool_name": "Bash",
    "tool_input": {"command": "pytest -q"},
    "cwd": os.getcwd(),
})
out = subprocess.check_output([sys.executable, "-m", "prompt_compact", "hook", "claude"], input=payload, text=True)
resp = json.loads(out)
assert resp["hookSpecificOutput"]["updatedInput"]["command"] .endswith("-m prompt_compact run -- pytest -q"), resp
assert "permissionDecision" not in resp["hookSpecificOutput"], resp
PY

# Copilot CLI hook file and preToolUse rewrite
f="$HOME/.copilot/hooks/prompt_compact.json"; grep -q '"prompt_compact"' "$f"
cop_out="$(printf '%s' '{"toolName":"bash","toolArgs":{"command":"git status"},"cwd":"'"$tmp"'"}' | python -m prompt_compact hook copilot preToolUse)"
grep -q 'prompt_compact run -- git status' <<<"$cop_out"

# Run a failing command and verify exact exit code + failure raw recovery
set +e
run_out="$(python -m prompt_compact run -- python3 -c 'import sys; [print("dup line") for _ in range(10)]; sys.exit(3)')"
rc=$?
set -e
test "$rc" -eq 3
grep -q 'prompt_compact raw' <<<"$run_out"
python -m prompt_compact raw --list | grep -q 'exit=3'
python -m prompt_compact raw | grep -q 'dup line'

# Text compaction and stats
txt="$(python -m prompt_compact text "Hi there, could you please inspect \`src/app.py\` in order to fix it?")"
grep -q 'src/app.py' <<<"$txt"
python -m prompt_compact stats --by surface | grep -q 'tool'
python -m prompt_compact tail -n 5 | grep -q 'text:balanced'

# Version and info
python -m prompt_compact --version | grep -q '^prompt-compact [0-9]'
python -m prompt_compact --info | grep -q 'Claude Code: installed'

# Uninstall preserves other hooks and removes ours; --purge deletes data
python3 - <<'PY'
import json, os
p = os.path.expanduser("~/.claude/settings.json")
s = json.load(open(p))
s["hooks"]["PreToolUse"].append({"hooks": [{"type": "command", "command": "echo mine"}]})
json.dump(s, open(p, "w"))
PY
python -m prompt_compact uninstall | grep -q 'python -m pip uninstall prompt-compact'
test ! -e "$HOME/.copilot/hooks/prompt_compact.json"
python3 - <<'PY'
import json, os
s = json.load(open(os.path.expanduser("~/.claude/settings.json")))
assert s["hooks"] == {"PreToolUse": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}, s
PY
test -f "$XDG_DATA_HOME/prompt-compact/prompt-compact.db"
python -m prompt_compact uninstall --purge --yes >/dev/null
test ! -e "$XDG_DATA_HOME/prompt-compact/prompt-compact.db"
echo "e2e OK"
