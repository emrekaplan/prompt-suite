"""Shared helpers for Mission Control tests."""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

from promptsuite.control import jobs, server

# The stdlib coverage gate only traces the calling thread. Propagate its tracer to the threads
# the server and job runner start, so their code counts as covered.
if sys.gettrace() is not None:  # pragma: no cover - only under the coverage gate
    threading.settrace(sys.gettrace())  # type: ignore[arg-type]


@contextlib.contextmanager
def which_patch(*args: Any, **kwargs: Any) -> Iterator[None]:
    """Patch shutil.which; a tool counts as installed when `which("promptsuite-<tool>")` is truthy.

    Tools run as `python -m promptsuite_<tool>` now, so `registry.tool_installed` is an import check.
    Tests that used to fake a console script on PATH use this to fake an installed package.
    """
    import shutil

    from promptsuite import registry

    with mock.patch("shutil.which", *args, **kwargs), mock.patch.object(
        registry, "tool_installed", side_effect=lambda t: bool(shutil.which(f"promptsuite-{t}"))
    ):
        yield


def env_for(root: Path) -> dict[str, str]:
    return {
        "PROMPTSUITE_HOME": str(root / "suite"),
        "PROMPTSUITE_TELEMETRY_HOME": str(root / "tel"),
        "PROMPTSUITE_COMPACT_HOME": str(root / "cmp"),
        "PROMPTSUITE_LIBRARY_HOME": str(root / "lib"),
        "PROMPTSUITE_SHIELD_HOME": str(root / "shield"),
        "PROMPTSUITE_ESTIMATE_HOME": str(root / "est"),
        "PROMPTSUITE_FLIGHTLOG_HOME": str(root / "fl"),
        "CLAUDE_CONFIG_DIR": str(root / "claude"),
        "COPILOT_HOME": str(root / "copilot"),
    }


def wait_idle(runner: jobs.JobRunner, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while runner.running() and time.monotonic() < deadline:
        runner.wait_for_change(-1, 0.05)


class FakeProc:
    """Stand-in for subprocess.Popen: yields scripted lines then exits."""

    def __init__(self, lines: list[str], code: int = 0, block: bool = False) -> None:
        self.stdout = iter(lines)
        self._code = code
        self._release = threading.Event()
        if not block:
            self._release.set()
        self.terminated = False
        self.killed = False

    def wait(self) -> int:
        self._release.wait(5)
        return -15 if self.terminated else self._code

    def terminate(self) -> None:
        self.terminated = True
        self._release.set()

    def kill(self) -> None:
        self.killed = True
        self._release.set()

    def poll(self) -> int | None:
        return self._code if self._release.is_set() else None


@contextlib.contextmanager
def running_server(root: Path, mode: str, runner: jobs.JobRunner | None = None) -> Iterator[server.ControlServer]:
    with mock.patch.dict(os.environ, env_for(root), clear=False), mock.patch("shutil.which", return_value=None):
        srv = server.create_server(port=0, default_days=7, cwd=root, mode=mode, runner=runner)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            yield srv
        finally:
            srv.shutdown()
            srv.server_close()
            thread.join(5)


def request(
    srv: server.ControlServer,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: Any = None,
    host: str | None = None,
    origin: bool | str = False,
) -> tuple[int, dict[str, str], bytes]:
    port = srv.server_port
    hdrs = {"Host": host or f"127.0.0.1:{port}"}
    if origin is True:
        hdrs["Origin"] = f"http://127.0.0.1:{port}"
    elif isinstance(origin, str):
        hdrs["Origin"] = origin
    raw = None
    if body is not None:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=raw, headers=hdrs)
        resp = conn.getresponse()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read()
    finally:
        conn.close()


def cookie_of(headers: dict[str, str]) -> str:
    return headers["set-cookie"].split(";")[0]
