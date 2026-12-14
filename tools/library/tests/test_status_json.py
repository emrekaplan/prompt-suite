"""`prompt-library status [--json]` mirrors `--info`."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from prompt_library import cli


class TestStatusJson(unittest.TestCase):
    def test_status_json(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
            os.environ,
            {"PROMPT_LIBRARY_HOME": os.path.join(td, "lib"), "CLAUDE_CONFIG_DIR": os.path.join(td, "c"),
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
            self.assertIn("prompt-library", plain.getvalue())


if __name__ == "__main__":
    unittest.main()
