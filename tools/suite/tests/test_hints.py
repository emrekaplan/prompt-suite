"""Hints name the interpreter that is running, not a bare `python` that may be a different install."""

from __future__ import annotations

import os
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
            exe = os.path.abspath("/opt/my python/bin/python3")
            self.assertEqual(launcher.py_cmd("prompt_suite", "on"), f"'{exe}' -m prompt_suite on")


if __name__ == "__main__":
    unittest.main()


class HookDetectionTests(unittest.TestCase):
    """`status` must recognise the hooks that install.py and `init` write today (`<python> -m prompt_x hook ...`)."""

    def test_current_forms_are_detected(self) -> None:
        from prompt_suite import registry

        names = ("prompt-estimate",)
        py = "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14"
        cases = [
            ({"type": "command", "command": f"{py} -m prompt_estimate hook claude"}, "claude"),
            ({"type": "command", "command": f"'{py}' -m prompt_estimate hook claude UserPromptSubmit"}, "claude"),
            ({"type": "command", "exec": py, "args": ["-m", "prompt_estimate", "hook", "copilot", "x"]}, "copilot"),
            ({"type": "command", "powershell": f"& '{py}' -m prompt_estimate hook copilot x"}, "copilot"),
            ({"type": "command", "bash": f"{py} -m prompt_estimate hook copilot x"}, "copilot"),
            ({"type": "command", "exec": "prompt-estimate", "args": ["hook", "copilot"]}, "copilot"),  # legacy
        ]
        for entry, client in cases:
            self.assertTrue(registry._entry_matches(entry, client, names), entry)
        self.assertFalse(registry._entry_matches({"command": f"{py} -m prompt_shield hook claude"}, "claude", names))


class ProbeTests(unittest.TestCase):
    def test_failed_probe_never_leaks_a_traceback(self) -> None:
        import subprocess

        from prompt_suite import registry

        bad = subprocess.CompletedProcess([], 1, "", "Traceback (most recent call last):\n  boom")
        with mock.patch.object(registry.subprocess, "run", return_value=bad):
            info = registry.probe_cli("compact")
        self.assertNotIn("Traceback", str(info["version"]))
