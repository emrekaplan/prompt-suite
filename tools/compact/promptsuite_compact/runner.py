"""Command runner: execute a command, compact its output, preserve exact exit code."""

from __future__ import annotations

import shlex
import subprocess
import sys

from . import config, filters, rewrite, store
from .launcher import localize


def run_command(
    argv: list[str],
    *,
    raw: bool = False,
    max_lines: int | None = None,
    cwd: str | None = None,
) -> int:
    """Run `argv`, compact stdout+stderr unless `raw` or bypassed, and return exact exit code."""
    if not argv:
        print("promptsuite-compact run: missing command after --", file=sys.stderr)
        return 2

    repo = config.detect_repo(cwd)
    cfg = config.effective_config(config.load_config(), repo=repo)
    effective_max = max_lines if max_lines is not None else int(cfg["max_lines"])

    if raw or config.env_bypass():
        try:
            raw_proc = subprocess.run(argv, cwd=cwd, check=False)
            return raw_proc.returncode
        except FileNotFoundError:
            print(f"promptsuite-compact run: command not found: {argv[0]}", file=sys.stderr)
            return 127

    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            check=False,
        )
    except FileNotFoundError:
        print(f"promptsuite-compact run: command not found: {argv[0]}", file=sys.stderr)
        return 127

    combined = proc.stdout or ""
    classified = rewrite.classify_argv(argv)
    cmd_key = classified[0] if classified else "generic"
    result = filters.compact_command_output(combined, command_key=cmd_key, max_lines=effective_max)

    raw_id: str | None = None
    output = result.text
    if proc.returncode != 0 and (result.omitted_lines > 0 or result.chars_saved > 0):
        raw_id = store.save_failure_raw(shlex.join(argv), proc.returncode, combined)
        hint = localize(f"[compacted {result.pct_saved:.0f}%: full output via `python -m promptsuite_compact raw {raw_id}`]\n")
        if output and not output.endswith("\n"):
            output += "\n"
        output += hint

    if output:
        sys.stdout.write(output)
        sys.stdout.flush()

    try:
        store.record_result(
            result,
            surface="tool",
            command=cmd_key,
            preset=str(cfg["preset"]),
            exit_code=proc.returncode,
            repo=repo,
            raw_id=raw_id,
        )
    except Exception as exc:  # noqa: BLE001 - stats recording must never break command execution
        store.log_error("runner:stats", exc)

    return proc.returncode
