#!/usr/bin/env python3
"""Scan lines ADDED by the PR with PromptSuite's own PromptSuite Shield rules (no third-party binary).

Dogfoods tools/shield (stdlib-only). Paths listed in .ci/secrets-allowed-paths.txt (test fixtures with
fake secrets) are skipped. Only the `secret` category blocks (PII matches are ignored). Exit: 0 clean or nothing to scan (noop), 1 findings, 2 internal error.
"""

from __future__ import annotations

import os

import argparse
import json
import subprocess
import sys
from pathlib import Path

from changed_lines import added_lines

ALLOWED = Path(os.environ.get("GATE_CONFIG", ".ci")) / "secrets-allowed-paths.txt"


def allowed_prefixes() -> tuple[str, ...]:
    if not ALLOWED.exists():
        return ()
    return tuple(ln.strip() for ln in ALLOWED.read_text(encoding="utf-8").splitlines()
                 if ln.strip() and not ln.startswith("#"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    try:
        skip = allowed_prefixes()
        lines = [(p, n, t) for p, n, t in added_lines(args.base) if not p.startswith(skip)]
    except Exception as exc:
        print(f"::error::secrets_scan internal error (fail-closed): {exc}")
        return 2
    if not lines:
        print("No added lines to scan (noop).")
        _metric({"noop": True})
        return 0
    env = {**os.environ, "PYTHONPATH": "tools/shield", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, "-m", "promptsuite_shield", "scan", "--json"],
        input="\n".join(t for _, _, t in lines), capture_output=True, text=True, env=env,
    )
    if proc.returncode == 0:
        print(f"Scanned {len(lines)} added lines: no secrets or PII found.")
        _metric({"lines_scanned": len(lines)})
        return 0
    if proc.returncode == 1:
        try:
            findings = [f for f in json.loads(proc.stdout).get("findings", []) if f.get("category") == "secret"]
        except (json.JSONDecodeError, AttributeError):
            print("::error::unparseable promptsuite_shield output (fail-closed)")
            return 2
        if not findings:
            print(f"Scanned {len(lines)} added lines: PII-only matches are ignored, no secrets.")
            _metric({"lines_scanned": len(lines)})
            return 0
        print("::error::Secret patterns found in lines added by this PR (values withheld):")
        for f in findings:
            print(f"  - rule={f.get('rule_id', '?')} severity={f.get('severity', '?')}")
        print("Remove the value, or ask a code owner to list a fixture path in .ci/secrets-allowed-paths.txt.")
        return 1
    print(f"::error::promptsuite_shield failed (exit {proc.returncode}); fail-closed:\n{proc.stderr[-1500:]}")
    return 2


def _metric(data: dict[str, object]) -> None:
    path = os.environ.get("GATE_METRICS_FILE")
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(data), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
