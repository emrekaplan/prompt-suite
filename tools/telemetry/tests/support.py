"""Shared test base: a temp directory plus a sandboxed PROMPTSUITE_TELEMETRY_HOME."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_telemetry import db


class HomeCase(unittest.TestCase):
    """Runs each test with PROMPTSUITE_TELEMETRY_HOME pointing inside a fresh temp dir (`self.tmp`).

    Subclasses tune it with class attributes: HOME_DIR (folder name under the temp dir),
    DROP_ENV (variables removed for the test) and CONNECT (open `self.conn` on the sandbox DB),
    or by overriding `extra_env()` to patch more variables.
    """

    HOME_DIR = "home"
    DROP_ENV: tuple = ()
    CONNECT = False

    def extra_env(self) -> dict:
        return {}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = {"PROMPTSUITE_TELEMETRY_HOME": str(self.tmp / self.HOME_DIR), **self.extra_env()}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in self.DROP_ENV:
            os.environ.pop(name, None)
        if self.CONNECT:
            self.conn = db.connect()
            self.addCleanup(self.conn.close)
