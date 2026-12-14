#!/usr/bin/env bash
# End-to-end smoke: build the wheel, `uv tool install` it into a clean HOME, then run
# hooks, outbound prompt blocking/redaction, PreToolUse ask/deny, scan/redact, and uninstall.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" XDG_DATA_HOME="$tmp/home/.local/share"
unset PROMPT_SHIELD_HOME PROMPT_SHIELD
mkdir -p "$HOME"
uv build --wheel --out-dir "$tmp/dist" "$here" >/dev/null
export UV_TOOL_DIR="$tmp/tools" UV_TOOL_BIN_DIR="$tmp/bin"
uv tool install "$tmp"/dist/*.whl >/dev/null
export PATH="$tmp/bin:$PATH"
command -v prompt-shield

prompt-shield init --apply >/dev/null
prompt-shield on
prompt-shield doctor

# Claude Code UserPromptSubmit blocks secret and writes redacted copy (no raw secret in reason/events)
python3 - <<'PY'
import json, os, subprocess
fake_key = "AKIA" + "IOSFODNN7EXAMPLE"
s = json.load(open(os.path.expanduser("~/.claude/settings.json")))
assert any(
    h.get("command") == "prompt-shield"
    for g in s["hooks"]["UserPromptSubmit"]
    for h in g.get("hooks", [])
)
payload = json.dumps({
    "hook_event_name": "UserPromptSubmit",
    "prompt": f"Use key {fake_key} twice: {fake_key}",
    "cwd": os.getcwd(),
})
out = subprocess.check_output(["prompt-shield", "hook", "claude"], input=payload, text=True)
resp = json.loads(out)
assert resp["decision"] == "block", resp
assert fake_key not in resp["reason"], resp

redacted = open(os.path.expanduser("~/.local/share/prompt-shield/last-redacted.txt")).read()
assert redacted == "Use key [REDACTED:AWS_KEY:1] twice: [REDACTED:AWS_KEY:1]", redacted

events = open(os.path.expanduser("~/.local/share/prompt-shield/events.jsonl")).read()
assert fake_key not in events and "aws_access_key" in events, events

# PreToolUse defaults to ask (never allow) on dangerous command
tool_payload = json.dumps({
    "hook_event_name": "PreToolUse",
    "tool_name": "Bash",
    "tool_input": {"command": "rm -rf /"},
    "cwd": os.getcwd(),
})
t_out = subprocess.check_output(["prompt-shield", "hook", "claude"], input=tool_payload, text=True)
t_resp = json.loads(t_out)
assert t_resp["hookSpecificOutput"]["permissionDecision"] == "ask", t_resp
PY

# Copilot CLI hook file and preToolUse
f="$HOME/.copilot/hooks/prompt_shield.json"; grep -q '"prompt-shield"' "$f"
cop_out="$(printf '%s' '{"toolName":"view","toolArgs":{"path":"/home/u/.ssh/id_rsa"},"cwd":"'"$tmp"'"}' | prompt-shield hook copilot preToolUse)"
grep -q '"permissionDecision": "ask"' <<<"$cop_out"

# Offline scan + SARIF + redact
leak="$tmp/leak.txt"
printf 'token = "AKIAIOSFODNN7EXAMPLE"\n' > "$leak"
set +e
sarif_out="$(prompt-shield scan "$leak" --sarif)"
rc=$?
set -e
test "$rc" -eq 1
grep -q '"version": "2.1.0"' <<<"$sarif_out"
prompt-shield redact "$leak" | grep -q '\[REDACTED:[A-Z_]*:1\]'

# Stats, tail, version, info
prompt-shield stats --by rule | grep -q 'aws_access_key'
prompt-shield tail -n 5 | grep -q 'BLOCK'
prompt-shield --version | grep -q '^prompt-shield [0-9]'
prompt-shield --info | grep -q 'Claude Code: installed'

# Uninstall preserves other hooks and removes ours; --purge deletes data
python3 - <<'PY'
import json, os
p = os.path.expanduser("~/.claude/settings.json")
s = json.load(open(p))
s["hooks"]["PreToolUse"].append({"hooks": [{"type": "command", "command": "echo mine"}]})
json.dump(s, open(p, "w"))
PY
prompt-shield uninstall | grep -q 'uv tool uninstall prompt-shield'
test ! -e "$HOME/.copilot/hooks/prompt_shield.json"
python3 - <<'PY'
import json, os
s = json.load(open(os.path.expanduser("~/.claude/settings.json")))
assert s["hooks"] == {"PreToolUse": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}, s
PY
test -f "$XDG_DATA_HOME/prompt-shield/events.jsonl"
prompt-shield uninstall --purge --yes >/dev/null
test ! -e "$XDG_DATA_HOME/prompt-shield/events.jsonl"
echo "e2e OK"
