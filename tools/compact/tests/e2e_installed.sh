#!/usr/bin/env bash
# End-to-end smoke: build the wheel, `uv tool install` it into a clean HOME, then run
# hooks, command compaction, failure raw recovery, prompt compaction, guard, and uninstall.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" XDG_DATA_HOME="$tmp/home/.local/share"
unset PROMPT_COMPACT_HOME PROMPT_COMPACT PROMPT_COMPACT_GUARD
mkdir -p "$HOME"
uv build --wheel --out-dir "$tmp/dist" "$here" >/dev/null
export UV_TOOL_DIR="$tmp/tools" UV_TOOL_BIN_DIR="$tmp/bin"
uv tool install "$tmp"/dist/*.whl >/dev/null
export PATH="$tmp/bin:$PATH"
command -v prompt-compact

prompt-compact init --apply >/dev/null
prompt-compact on
prompt-compact doctor

# Claude Code PreToolUse rewrites allowlisted command without setting permissionDecision
python3 - <<'PY'
import json, os, subprocess
s = json.load(open(os.path.expanduser("~/.claude/settings.json")))
h = s["hooks"]["PreToolUse"][0]["hooks"][0]
assert h["command"] == "prompt-compact" and h["args"] == ["hook", "claude"], h
payload = json.dumps({
    "hook_event_name": "PreToolUse",
    "tool_name": "Bash",
    "tool_input": {"command": "pytest -q"},
    "cwd": os.getcwd(),
})
out = subprocess.check_output(["prompt-compact", "hook", "claude"], input=payload, text=True)
resp = json.loads(out)
assert resp["hookSpecificOutput"]["updatedInput"]["command"] == "prompt-compact run -- pytest -q", resp
assert "permissionDecision" not in resp["hookSpecificOutput"], resp
PY

# Copilot CLI hook file and preToolUse rewrite
f="$HOME/.copilot/hooks/prompt_compact.json"; grep -q '"prompt-compact"' "$f"
cop_out="$(printf '%s' '{"toolName":"bash","toolArgs":{"command":"git status"},"cwd":"'"$tmp"'"}' | prompt-compact hook copilot preToolUse)"
grep -q 'prompt-compact run -- git status' <<<"$cop_out"

# Run a failing command and verify exact exit code + failure raw recovery
set +e
run_out="$(prompt-compact run -- python3 -c 'import sys; [print("dup line") for _ in range(10)]; sys.exit(3)')"
rc=$?
set -e
test "$rc" -eq 3
grep -q 'prompt-compact raw' <<<"$run_out"
prompt-compact raw --list | grep -q 'exit=3'
prompt-compact raw | grep -q 'dup line'

# Text compaction and stats
txt="$(prompt-compact text "Hi there, could you please inspect \`src/app.py\` in order to fix it?")"
grep -q 'src/app.py' <<<"$txt"
prompt-compact stats --by surface | grep -q 'tool'
prompt-compact tail -n 5 | grep -q 'text:balanced'

# Version and info
prompt-compact --version | grep -q '^prompt-compact [0-9]'
prompt-compact --info | grep -q 'Claude Code: installed'

# Uninstall preserves other hooks and removes ours; --purge deletes data
python3 - <<'PY'
import json, os
p = os.path.expanduser("~/.claude/settings.json")
s = json.load(open(p))
s["hooks"]["PreToolUse"].append({"hooks": [{"type": "command", "command": "echo mine"}]})
json.dump(s, open(p, "w"))
PY
prompt-compact uninstall | grep -q 'uv tool uninstall prompt-compact'
test ! -e "$HOME/.copilot/hooks/prompt_compact.json"
python3 - <<'PY'
import json, os
s = json.load(open(os.path.expanduser("~/.claude/settings.json")))
assert s["hooks"] == {"PreToolUse": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}, s
PY
test -f "$XDG_DATA_HOME/prompt-compact/prompt-compact.db"
prompt-compact uninstall --purge --yes >/dev/null
test ! -e "$XDG_DATA_HOME/prompt-compact/prompt-compact.db"
echo "e2e OK"
