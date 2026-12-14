"""`prompt-compact status --json` mirrors `--info --json`."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from prompt_compact import cli


class TestStatusJson(unittest.TestCase):
    def test_status_json(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
            os.environ,
            {"PROMPT_COMPACT_HOME": os.path.join(td, "d"), "CLAUDE_CONFIG_DIR": os.path.join(td, "c"),
             "COPILOT_HOME": os.path.join(td, "p"), "PROMPT_COMPACT": ""},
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
            self.assertIn("prompt-compact", plain.getvalue())


if __name__ == "__main__":
    unittest.main()
