#!/usr/bin/env bash
# End-to-end smoke: build the wheel, `uv tool install` it into a clean HOME, then run the
# commands exactly as the hook configs do and check Claude Code and Copilot prompts are recorded.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" XDG_DATA_HOME="$tmp/home/.local/share" PROMPT_TELEMETRY_USER=e2e-user
unset PROMPT_TELEMETRY_HOME
mkdir -p "$HOME"
uv build --wheel --out-dir "$tmp/dist" "$here" >/dev/null
export UV_TOOL_DIR="$tmp/tools" UV_TOOL_BIN_DIR="$tmp/bin"
uv tool install "$tmp"/dist/*.whl >/dev/null
export PATH="$tmp/bin:$PATH"
command -v prompt-telemetry; command -v prompt_telemetry
prompt-telemetry init --apply >/dev/null
prompt-telemetry on
# Claude Code: hook command comes from ~/.claude/settings.json
python3 - <<'PY'
import json, os
s = json.load(open(os.path.expanduser("~/.claude/settings.json")))
h = s["hooks"]["UserPromptSubmit"][0]["hooks"][0]
assert h["command"] == "prompt-telemetry" and h["args"] == ["hook", "claude"], h
PY
printf '%s' '{"session_id":"c1","prompt_id":"cp1","transcript_path":"'"$tmp"'/t.jsonl","cwd":"'"$tmp"'","hook_event_name":"UserPromptSubmit","prompt":"hello from claude"}' | prompt-telemetry hook claude
# Copilot CLI: hook file written by init --apply
f="$HOME/.copilot/hooks/prompt_telemetry.json"; grep -q '"prompt-telemetry"' "$f"
printf '%s' '{"sessionId":"g1","timestamp":1765060000000,"cwd":"'"$tmp"'","prompt":"hello from copilot"}' | prompt-telemetry hook copilot userPromptSubmitted
# Legacy alias still works
printf '%s' '{"session_id":"c2","prompt_id":"cp2","transcript_path":"'"$tmp"'/t.jsonl","cwd":"'"$tmp"'","hook_event_name":"UserPromptSubmit","prompt":"via alias"}' | prompt_telemetry hook claude
out="$(prompt-telemetry sql "SELECT p.client, s.username, p.started_at, p.prompt_preview FROM prompts p JOIN sessions s USING(session_id) ORDER BY p.started_at" --format csv)"
echo "$out"
for want in "claude-code,e2e-user" "copilot-cli,e2e-user" "hello from claude" "hello from copilot" "via alias"; do
  grep -q "$want" <<<"$out" || { echo "MISSING: $want"; exit 1; }
done
test -f "$XDG_DATA_HOME/prompt-telemetry/prompt-telemetry.db"
# Tamper evidence: chain verifies, anchor lives outside the data folder, an edit is caught
prompt-telemetry anchor set --file "$tmp/anchors/anchors.jsonl" >/dev/null
prompt-telemetry anchor
prompt-telemetry verify | tee "$tmp/v.txt"
grep -q "sealed records: 3" "$tmp/v.txt"
python3 -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(\"UPDATE prompts SET prompt_preview='forged' WHERE prompt_preview='hello from claude'\"); c.commit()" "$XDG_DATA_HOME/prompt-telemetry/prompt-telemetry.db"
if prompt-telemetry verify; then echo "tampering NOT detected"; exit 1; fi
echo "e2e OK"
