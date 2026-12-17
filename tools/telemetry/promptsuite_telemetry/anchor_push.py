"""Background `git add/commit/push` for `anchor set --git`.

Run as `python -m promptsuite_telemetry.anchor_push REPO NAME MESSAGE LOG_PATH` (argv list, no shell).
Failures are appended to the telemetry error log; this process never prints or raises.
"""

from __future__ import annotations

import datetime
import os
import subprocess
import sys

from . import db

STEPS = (("add", None), ("commit", "-q"), ("push", "-q"))


def run(repo: str, name: str, msg: str, log_path: str) -> int:
    for step in (["add", "--", name], ["commit", "-q", "-m", msg], ["push", "-q"]):
        try:
            res = subprocess.run(["git", "-C", repo, *step], capture_output=True, text=True, timeout=60)
            code, out = res.returncode, (res.stderr or res.stdout or f"exit {res.returncode}")
        except (OSError, subprocess.SubprocessError) as exc:
            code, out = 1, repr(exc)
        if code != 0:
            _log(log_path, f"anchor git {step[0]}: {out.strip().splitlines()[0][:200] if out.strip() else 'failed'}")
            return code
    return 0


def _log(log_path: str, message: str) -> None:
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        d = os.path.dirname(log_path)
        if d:
            os.makedirs(d, mode=0o700, exist_ok=True)
        db._append_bounded_log(log_path, f"{ts} {message}")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 4:
        return 2
    return run(*args)


if __name__ == "__main__":
    raise SystemExit(main())
