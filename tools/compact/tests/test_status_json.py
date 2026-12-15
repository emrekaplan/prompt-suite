"""`promptsuite-compact status --json` mirrors `--info --json`."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from promptsuite_compact import cli


class TestStatusJson(unittest.TestCase):
    def test_status_json(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
            os.environ,
            {"PROMPTSUITE_COMPACT_HOME": os.path.join(td, "d"), "CLAUDE_CONFIG_DIR": os.path.join(td, "c"),
             "COPILOT_HOME": os.path.join(td, "p"), "PROMPTSUITE_COMPACT": ""},
        ):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(["status", "--json"]), 0)
            data = json.loads(out.getvalue())
            self.assertIn("enabled", data)
            self.assertIn("hooks", data)
            plain = io.StringIO()
            with redirect_stdout(plain):
                self.assertEqual(cli.main(["status"]), 0)
            self.assertIn("promptsuite-compact", plain.getvalue())


if __name__ == "__main__":
    unittest.main()

    def _run(self, argv):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
            os.environ,
            {"PROMPTSUITE_COMPACT_HOME": os.path.join(td, "d"), "CLAUDE_CONFIG_DIR": os.path.join(td, "c"),
             "COPILOT_HOME": os.path.join(td, "p"), "PROMPTSUITE_COMPACT": ""},
        ):
            out = io.StringIO()
            with redirect_stdout(out):
                rc = cli.main(argv)
            return rc, out.getvalue()

    def test_short_version_flag(self) -> None:
        rc, out = self._run(["-V"])
        self.assertEqual(rc, 0)
        self.assertIn("promptsuite-compact", out)

    def test_doctor_json(self) -> None:
        rc, out = self._run(["doctor", "--json"])
        data = json.loads(out)
        self.assertEqual(rc, 0 if data["ok"] else 1)
        self.assertFalse(data["database"]["initialized"])
        self.assertEqual(set(data["hooks"]), {"claude", "copilot"})
