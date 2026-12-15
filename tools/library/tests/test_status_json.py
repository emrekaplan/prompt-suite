"""`promptsuite-library status [--json]` mirrors `--info`."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from promptsuite_library import cli


class TestStatusJson(unittest.TestCase):
    def test_status_json(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
            os.environ,
            {"PROMPTSUITE_LIBRARY_HOME": os.path.join(td, "lib"), "CLAUDE_CONFIG_DIR": os.path.join(td, "c"),
             "COPILOT_HOME": os.path.join(td, "p")},
        ):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(["status", "--json"]), 0)
            data = json.loads(out.getvalue())
            self.assertIn("prefix", data)
            self.assertIn("templates", data)
            plain = io.StringIO()
            with redirect_stdout(plain):
                self.assertEqual(cli.main(["status"]), 0)
            self.assertIn("promptsuite-library", plain.getvalue())

    def test_short_version_and_doctor_json(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
            os.environ,
            {"PROMPTSUITE_LIBRARY_HOME": os.path.join(td, "lib"), "CLAUDE_CONFIG_DIR": os.path.join(td, "c"),
             "COPILOT_HOME": os.path.join(td, "p")},
        ):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(["-V"]), 0)
            self.assertIn("promptsuite-library", out.getvalue())
            out = io.StringIO()
            with redirect_stdout(out):
                rc = cli.main(["doctor", "--json"])
            data = json.loads(out.getvalue())
            self.assertEqual(rc, 0 if data["ok"] else 1)
            self.assertIn("templates", data)
            self.assertIn("synced_entries", data)


if __name__ == "__main__":
    unittest.main()
