"""Hints name the interpreter that is running, not a bare `python` that may be a different install."""

from __future__ import annotations

import sys
import unittest
from unittest import mock

from prompt_suite import launcher


class LocalizeTests(unittest.TestCase):
    def test_hint_uses_running_interpreter(self) -> None:
        out = launcher.localize("Run `python -m prompt_shield on` then `python -m pip uninstall x`")
        self.assertNotIn("`python -m", out)
        self.assertIn("-m prompt_shield on", out)
        self.assertIn("-m pip uninstall x", out)

    def test_path_with_spaces_is_quoted(self) -> None:
        with mock.patch.object(sys, "executable", "/opt/my python/bin/python3"), mock.patch("os.name", "posix"):
            self.assertEqual(launcher.py_cmd("prompt_suite", "on"), "'/opt/my python/bin/python3' -m prompt_suite on")


if __name__ == "__main__":
    unittest.main()
