"""Background `git add/commit/push` for `anchor set --git`.

Run as `python -m promptsuite_flightlog.anchor_push REPO NAME MESSAGE LOG_PATH` (argv list, no shell).
Failures are appended to the flightlog error log; this process never prints or raises.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import boundedlog, config


def run(repo: str, name: str, msg: str, log_path: str) -> int:
    for step in (["add", "--", name], ["commit", "-q", "-m", msg], ["push", "-q"]):
        try:
            res = subprocess.run(
                ["git", "-C", repo, *step],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            code = res.returncode
            out = res.stderr or res.stdout or f"exit {res.returncode}"
        except (OSError, subprocess.SubprocessError) as exc:
            code, out = 1, repr(exc)
        if code != 0:
            first_line = out.strip().splitlines()[0][:200] if out.strip() else "failed"
            _log(log_path, f"anchor git {step[0]}: {first_line}")
            return code
    return 0


def _log(log_path: str, message: str) -> None:
    try:
        d = os.path.dirname(log_path)
        if d:
            os.makedirs(d, mode=0o700, exist_ok=True)
        boundedlog.append_line(Path(log_path), f"{config.now_iso()} {message}")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 4:
        return 2
    return run(*args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
