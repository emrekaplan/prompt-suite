#!/usr/bin/env python3
"""Run one gate check, stream its output, enforce a timeout, and write a JSON evidence record.

Usage: run_check.py --name <check> --timeout <sec> -- <command...>
Writes $EVIDENCE_DIR/check-<name>.json. Exit code = the command's exit code
(124 on timeout, 127 if the command is not found). A command may add metrics by writing
a JSON object to the path in $GATE_METRICS_FILE.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

TAIL_LINES = 200


def git_head() -> str:
    r = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else "unknown"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--timeout", type=int, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    cmd: list[str] = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not cmd:
        print("run_check.py: missing command", file=sys.stderr)
        return 2

    evidence_dir = Path(os.environ.get("EVIDENCE_DIR", "gate-evidence"))
    evidence_dir.mkdir(parents=True, exist_ok=True)
    metrics_file = evidence_dir / f"metrics-{args.name}.json"
    metrics_file.unlink(missing_ok=True)
    env = {**os.environ, "GATE_METRICS_FILE": str(metrics_file)}

    tail: deque[str] = deque(maxlen=TAIL_LINES)
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    timed_out = False
    print(f"::group::[gate] {args.name}: {' '.join(cmd)}", flush=True)
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            errors="replace", env=env, start_new_session=True,
        )
    except FileNotFoundError as exc:
        rc = 127
        tail.append(f"{exc}\n")
    else:
        def pump() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                sys.stdout.write(line)
                tail.append(line)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            rc = proc.wait(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(proc.pid, signal.SIGKILL)  # whole process group: mvn forks, pytest workers
            proc.wait()
            rc = 124
            tail.append(f"\n[gate] TIMEOUT after {args.timeout}s\n")
        reader.join(timeout=10)
    duration = round(time.monotonic() - t0, 2)
    print("::endgroup::", flush=True)

    metrics: dict[str, object] = {}
    if metrics_file.exists():
        try:
            metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            metrics = {"metrics_error": "unparseable metrics file"}

    record = {
        "name": args.name,
        "command": cmd,
        "status": "PASS" if rc == 0 else "FAIL",
        "exit_code": rc,
        "timed_out": timed_out,
        "duration_sec": duration,
        "started_utc": started.isoformat(),
        "head_sha": git_head(),
        "base_sha": os.environ.get("BASE_SHA", ""),
        "metrics": metrics,
        "output_tail": "".join(tail)[-4000:],
    }
    out = evidence_dir / f"check-{args.name}.json"
    out.write_text(json.dumps(record, indent=2), encoding="utf-8")
    verdict = "PASS" if rc == 0 else f"FAIL (exit {rc}{', timeout' if timed_out else ''})"
    print(f"[gate] {args.name}: {verdict} in {duration}s", flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
