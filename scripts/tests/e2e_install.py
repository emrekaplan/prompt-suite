#!/usr/bin/env python3
"""End-to-end: install every tool with scripts/install.py into a fresh venv, then prove there is no exe.

Runs on Linux, macOS and Windows (CI). No uv, no sha256sum. Checks that
  1. the venv has no console-script launchers (prompt-*.exe on Windows),
  2. every hook in the Claude and Copilot configs is `<absolute python> -m prompt_<tool> ...`,
  3. each hook runs with an almost empty environment (what a sandbox gives it) and exits 0,
  4. `/promptsuite` skill files exist, `run` runs read-only commands and prints toggles,
  5. uninstall removes the hooks, the skills and the packages.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ("telemetry", "compact", "library", "shield", "estimate", "suite")


def check(cond: bool, message: str) -> None:
    if not cond:
        print(f"FAIL: {message}", file=sys.stderr)
        raise SystemExit(1)
    print(f"ok: {message}")


def run(cmd: list[str], env: dict[str, str], **kw) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, env=env, capture_output=True, text=True, **kw)


def hook_entries(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out: list[dict] = []
    for items in data.get("hooks", {}).values():
        for item in items:
            out.extend(item["hooks"] if isinstance(item, dict) and "hooks" in item else [item])
    return out


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td).resolve()
        home = tmp / "home"
        home.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith("PROMPT_")}
        env.update(
            HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "AppData" / "Roaming"),
            LOCALAPPDATA=str(home / "AppData" / "Local"), XDG_DATA_HOME=str(home / ".local" / "share"),
            CLAUDE_CONFIG_DIR=str(home / ".claude"), COPILOT_HOME=str(home / ".copilot"), PYTHONUTF8="1",
        )
        venv = tmp / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        bindir = venv / ("Scripts" if os.name == "nt" else "bin")
        py = str(bindir / ("python.exe" if os.name == "nt" else "python"))

        res = run([py, str(ROOT / "scripts" / "install.py"), "--yes", "--installer", "pip", "--source", str(ROOT / "tools")], env)
        print(res.stdout[-1500:], res.stderr[-1500:])
        check(res.returncode == 0, "install.py --yes installs all six tools and registers hooks")

        launchers = sorted(p.name for p in bindir.iterdir() if p.name.lower().startswith("prompt"))
        check(launchers == [], f"no console-script launchers in {bindir.name}/ (found: {launchers})")

        claude = home / ".claude" / "settings.json"
        copilot_files = sorted((home / ".copilot" / "hooks").glob("prompt_*.json"))
        check(claude.is_file() and len(copilot_files) >= 4, "Claude settings and four Copilot hook files written")
        entries = [("claude", e) for e in hook_entries(claude) if "prompt_" in json.dumps(e)]
        for f in copilot_files:
            entries += [("copilot", e) for e in hook_entries(f)]
        check(len(entries) >= 10, f"{len(entries)} hook entries found")

        minimal = {k: v for k, v in os.environ.items() if k in ("SystemRoot", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")}
        minimal.update({k: env[k] for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME",
                                             "CLAUDE_CONFIG_DIR", "COPILOT_HOME")})
        for client, e in entries:
            if "powershell" in e:  # Windows Copilot form: & 'C:\\python.exe' -m prompt_x hook copilot ev
                m = re.fullmatch(r"& '((?:[^']|'')+)' (.*)", e["powershell"])
                check(m is not None, f"powershell hook is `& '<python>' -m ...`: {e['powershell']}")
                assert m is not None
                exe, e = m.group(1).replace("''", "'"), {"args": m.group(2).split()}
            else:
                exe = e["command"] if client == "claude" else e["exec"]
            check(os.path.isabs(exe) and Path(exe).is_file(), f"{client} hook uses an existing absolute interpreter")
            check(e["args"][:1] == ["-m"] and e["args"][1].startswith("prompt_"), f"{client} hook is `python -m prompt_*`")
            check(Path(exe).suffix.lower() != ".exe" or Path(exe).name.lower().startswith("python"), "hook exe is the interpreter only")
            r = run([exe, *e["args"]], minimal, input=json.dumps({"prompt": "hello", "cwd": str(tmp)}), timeout=60)
            check(r.returncode == 0, f"{client} {e['args'][1]} hook runs with a minimal environment (rc={r.returncode} {r.stderr[:200]})")

        for host in (".claude", ".copilot"):
            check((home / host / "skills" / "promptsuite" / "SKILL.md").is_file(), f"/promptsuite skill written for {host}")
        r = run([py, "-m", "prompt_suite", "run", "shield", "status"], env)
        check(r.returncode == 0, f"`run shield status` (read-only) works: {r.stdout.strip()[:80]}")
        r = run([py, "-m", "prompt_suite", "run", "shield", "on"], env)
        check(r.returncode == 3 and "-m prompt_shield on" in r.stderr, "`run shield on` prints the terminal command and does not run")
        r = run([py, "-m", "prompt_shield", "on"], env)
        check(r.returncode == 0 and "on" in r.stdout, f"the printed command works in a terminal: {r.stdout.strip()[:80]}")

        res = run([py, str(ROOT / "scripts" / "install.py"), "--yes", "--installer", "pip", "--source", str(ROOT / "tools")], env)
        print(res.stdout[-1500:], res.stderr[-1500:])
        check(res.returncode == 0, "install.py --yes installs all six tools and registers hooks")

        launchers = sorted(p.name for p in bindir.iterdir() if p.name.lower().startswith("prompt"))
        check(launchers == [], f"no console-script launchers in {bindir.name}/ (found: {launchers})")

        claude = home / ".claude" / "settings.json"
        copilot_files = sorted((home / ".copilot" / "hooks").glob("prompt_*.json"))
        check(claude.is_file() and len(copilot_files) >= 4, "Claude settings and four Copilot hook files written")
        entries = [("claude", e) for e in hook_entries(claude) if "prompt_" in json.dumps(e)]
        for f in copilot_files:
            entries += [("copilot", e) for e in hook_entries(f)]
        check(len(entries) >= 10, f"{len(entries)} hook entries found")

        minimal = {k: v for k, v in os.environ.items() if k in ("SystemRoot", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")}
        minimal.update({k: env[k] for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME",
                                             "CLAUDE_CONFIG_DIR", "COPILOT_HOME")})
        for client, e in entries:
            if "powershell" in e:  # Windows Copilot form: & 'C:\\python.exe' -m prompt_x hook copilot ev
                m = re.fullmatch(r"& '((?:[^']|'')+)' (.*)", e["powershell"])
                check(m is not None, f"powershell hook is `& '<python>' -m ...`: {e['powershell']}")
                assert m is not None
                exe, e = m.group(1).replace("''", "'"), {"args": m.group(2).split()}
            else:
                exe = e["command"] if client == "claude" else e["exec"]
            check(os.path.isabs(exe) and Path(exe).is_file(), f"{client} hook uses an existing absolute interpreter")
            check(e["args"][:1] == ["-m"] and e["args"][1].startswith("prompt_"), f"{client} hook is `python -m prompt_*`")
            check(Path(exe).suffix.lower() != ".exe" or Path(exe).name.lower().startswith("python"), "hook exe is the interpreter only")
            r = run([exe, *e["args"]], minimal, input=json.dumps({"prompt": "hello", "cwd": str(tmp)}), timeout=60)
            check(r.returncode == 0, f"{client} {e['args'][1]} hook runs with a minimal environment (rc={r.returncode} {r.stderr[:200]})")

        for host in (".claude", ".copilot"):
            check((home / host / "skills" / "promptsuite" / "SKILL.md").is_file(), f"/promptsuite skill written for {host}")
        r = run([py, "-m", "prompt_suite", "run", "shield", "status"], env)
        check(r.returncode == 0, f"`run shield status` (read-only) works: {r.stdout.strip()[:80]}")
        r = run([py, "-m", "prompt_suite", "run", "compact", "ste", "on"], env)
        check(r.returncode == 3 and "-m prompt_compact ste on" in r.stderr, "`run compact ste on` prints the terminal command")

        res = run([py, str(ROOT / "scripts" / "install.py"), "--upgrade", "--yes", "--installer", "pip", "--source", str(ROOT / "tools")], env)
        print(res.stdout[-800:], res.stderr[-800:])
        check(res.returncode == 0, "install.py --upgrade --yes reinstalls every tool and refreshes hooks")
        check(all(f.exists() for f in copilot_files) and "prompt_" in claude.read_text(encoding="utf-8"), "hooks still registered after upgrade")

        res = run([py, str(ROOT / "scripts" / "install.py"), "--uninstall", "--yes", "--hosts", "copilot", "--installer", "pip"], env)
        print(res.stdout[-800:], res.stderr[-800:])
        check(res.returncode == 0, "install.py --uninstall --hosts copilot succeeds")
        check(not any(f.exists() for f in copilot_files), "Copilot hook files removed, Claude not asked")
        check("prompt_" in claude.read_text(encoding="utf-8"), "Claude hooks untouched by a Copilot-only uninstall")
        still = run([py, "-c", "import importlib.util as u; print(bool(u.find_spec('prompt_shield')))"], env)
        check(still.stdout.strip() == "True", "packages kept while Claude hooks remain")
        res = run([py, str(ROOT / "scripts" / "install.py"), "--upgrade", "--yes", "--installer", "pip", "--source", str(ROOT / "tools")], env)
        check(res.returncode == 0, "upgrade keeps the previous choice (Claude only)")
        check(not any(f.exists() for f in copilot_files), "upgrade did not re-register Copilot hooks")

        res = run([py, str(ROOT / "scripts" / "install.py"), "--uninstall", "--yes", "--installer", "pip"], env)
        print(res.stdout[-800:], res.stderr[-800:])
        check(res.returncode == 0, "install.py --uninstall --yes removes everything")
        check(not any(f.exists() for f in copilot_files), "Copilot hook files removed")
        claude_text = claude.read_text(encoding="utf-8") if claude.exists() else ""
        check("prompt_" not in claude_text and "prompt-" not in claude_text, "Claude hooks and status line removed from settings.json")
        check(not (home / ".claude" / "skills" / "promptsuite").exists(), "/promptsuite skill removed")
        left = run([py, "-c", "import importlib.util as u; print([m for m in ('prompt_shield','prompt_suite','prompt_compact') if u.find_spec(m)])"], env)
        check(left.stdout.strip() == "[]", f"packages uninstalled ({left.stdout.strip()})")
    print("e2e OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
