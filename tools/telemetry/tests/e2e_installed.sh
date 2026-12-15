#!/usr/bin/env bash
# End-to-end smoke: build the wheel, `pip install` into a venv it into a clean HOME, then run the
# commands exactly as the hook configs do and check Claude Code and Copilot prompts are recorded.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" XDG_DATA_HOME="$tmp/home/.local/share" PROMPT_TELEMETRY_USER=e2e-user
unset PROMPT_TELEMETRY_HOME
mkdir -p "$HOME"
uv build --wheel --out-dir "$tmp/dist" "$here" >/dev/null
# One venv, wheels only: no console-script launchers (.exe on Windows) may appear.
python3 -m venv "$tmp/venv"
PY="$tmp/venv/bin/python"
"$PY" -m pip install -q "$tmp"/dist/*.whl
if ls "$tmp/venv/bin" | grep -q '^prompt-'; then echo "console scripts were installed" >&2; exit 1; fi
python() { "$PY" "$@"; }
python3() { "$PY" "$@"; }
if command -v prompt_telemetry; then echo "removed alias is still installed"; exit 1; fi
python -m prompt_telemetry init --apply >/dev/null
python -m prompt_telemetry on
# Claude Code: hook command comes from ~/.claude/settings.json
python3 - <<'PY'
import json, os
s = json.load(open(os.path.expanduser("~/.claude/settings.json")))
h = s["hooks"]["UserPromptSubmit"][0]["hooks"][0]
assert os.path.isabs(h["command"]) and h["args"] == ["-m", "prompt_telemetry", "hook", "claude"], h
PY
printf '%s' '{"session_id":"c1","prompt_id":"cp1","transcript_path":"'"$tmp"'/t.jsonl","cwd":"'"$tmp"'","hook_event_name":"UserPromptSubmit","prompt":"hello from claude"}' | python -m prompt_telemetry hook claude
# Copilot CLI: hook file written by init --apply
f="$HOME/.copilot/hooks/prompt_telemetry.json"; grep -q '"prompt_telemetry"' "$f"
printf '%s' '{"sessionId":"g1","timestamp":1765060000000,"cwd":"'"$tmp"'","prompt":"hello from copilot"}' | python -m prompt_telemetry hook copilot userPromptSubmitted
printf '%s' '{"session_id":"c2","prompt_id":"cp2","transcript_path":"'"$tmp"'/t.jsonl","cwd":"'"$tmp"'","hook_event_name":"UserPromptSubmit","prompt":"second prompt"}' | python -m prompt_telemetry hook claude
out="$(python -m prompt_telemetry sql "SELECT p.client, s.username, p.started_at, p.prompt_preview FROM prompts p JOIN sessions s USING(session_id) ORDER BY p.started_at" --format csv)"
echo "$out"
for want in "claude-code,e2e-user" "copilot-cli,e2e-user" "hello from claude" "hello from copilot" "second prompt"; do
  grep -q "$want" <<<"$out" || { echo "MISSING: $want"; exit 1; }
done
test -f "$XDG_DATA_HOME/prompt-telemetry/prompt-telemetry.db"
# Tamper evidence: chain verifies, anchor lives outside the data folder, an edit is caught
python -m prompt_telemetry anchor set --file "$tmp/anchors/anchors.jsonl" >/dev/null
python -m prompt_telemetry anchor
python -m prompt_telemetry verify | tee "$tmp/v.txt"
grep -q "sealed records: 3" "$tmp/v.txt"
python3 -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(\"UPDATE prompts SET prompt_preview='forged' WHERE prompt_preview='hello from claude'\"); c.commit()" "$XDG_DATA_HOME/prompt-telemetry/prompt-telemetry.db"
if python -m prompt_telemetry verify; then echo "tampering NOT detected"; exit 1; fi
# Version and info (read-only)
python -m prompt_telemetry --version | tee "$tmp/ver.txt"
grep -q "^prompt-telemetry [0-9]" "$tmp/ver.txt"; grep -q "database schema: [0-9]* (current)" "$tmp/ver.txt"
python -m prompt_telemetry --info | tee "$tmp/info.txt" >/dev/null
for want in "prompts:     3" "Claude Code: installed" "Copilot CLI: installed" "last anchor"; do
  grep -q "$want" "$tmp/info.txt" || { echo "info MISSING: $want"; cat "$tmp/info.txt"; exit 1; }
done
# Upgrade path: hooks that still name the console script (an .exe launcher) are rewritten to python -m
python3 - <<'PY'
import json, os
p = os.path.expanduser("~/.claude/settings.json")
s = json.load(open(p))
for groups in s["hooks"].values():
    for g in groups:
        for h in g["hooks"]:
            if h.get("args", [])[:2] == ["-m", "prompt_telemetry"]:
                h["command"], h["args"] = "prompt-telemetry", ["hook", "claude"]
json.dump(s, open(p, "w"))
PY
grep -q '"command": *"prompt-telemetry"' "$HOME/.claude/settings.json" || grep -q '"prompt-telemetry"' "$HOME/.claude/settings.json"
python -m prompt_telemetry init --apply >/dev/null
if grep -q '"prompt-telemetry"' "$HOME/.claude/settings.json"; then echo "legacy hooks not migrated"; exit 1; fi
# Uninstall removes both tools' hooks, keeps other hooks and the data
python3 - <<'PY'
import json, os
p = os.path.expanduser("~/.claude/settings.json")
s = json.load(open(p)); s["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "echo mine"})
json.dump(s, open(p, "w"))
PY
python -m prompt_telemetry uninstall | tee "$tmp/un.txt"
grep -q "python -m pip uninstall prompt-telemetry" "$tmp/un.txt"
test ! -e "$HOME/.copilot/hooks/prompt_telemetry.json"
python3 - <<'PY'
import json, os
s = json.load(open(os.path.expanduser("~/.claude/settings.json")))
assert s["hooks"] == {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}, s
PY
test -f "$XDG_DATA_HOME/prompt-telemetry/prompt-telemetry.db"
python -m prompt_telemetry uninstall --purge --yes >/dev/null
test ! -e "$XDG_DATA_HOME/prompt-telemetry/prompt-telemetry.db"
echo "e2e OK"
