"""Hints name the interpreter that is running, not a bare `python` that may be a different install."""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

from promptsuite import launcher


class LocalizeTests(unittest.TestCase):
    def test_hint_uses_running_interpreter(self) -> None:
        out = launcher.localize("Run `python -m promptsuite_shield on` then `python -m pip uninstall x`")
        self.assertNotIn("`python -m", out)
        self.assertIn("-m promptsuite_shield on", out)
        self.assertIn("-m pip uninstall x", out)

    def test_path_with_spaces_is_quoted(self) -> None:
        with mock.patch.object(sys, "executable", "/opt/my python/bin/python3"), mock.patch("os.name", "posix"):
            exe = os.path.abspath("/opt/my python/bin/python3")
            self.assertEqual(launcher.py_cmd("promptsuite", "on"), f"'{exe}' -m promptsuite on")


if __name__ == "__main__":
    unittest.main()


class HookDetectionTests(unittest.TestCase):
    """`status` must recognise the hooks that install.py and `init` write today (`<python> -m promptsuite_x hook ...`)."""

    def test_current_forms_are_detected(self) -> None:
        from promptsuite import registry

        py = "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14"
        for name in ("promptsuite-estimate", "promptsuite-flightlog"):
            mod = name.replace("-", "_")
            cases = [
                ({"type": "command", "command": f"{py} -m {mod} hook claude"}, "claude"),
                ({"type": "command", "command": f"'{py}' -m {mod} hook claude UserPromptSubmit"}, "claude"),
                ({"type": "command", "exec": py, "args": ["-m", mod, "hook", "copilot", "x"]}, "copilot"),
                ({"type": "command", "powershell": f"& '{py}' -m {mod} hook copilot x"}, "copilot"),
                ({"type": "command", "bash": f"{py} -m {mod} hook copilot x"}, "copilot"),
            ]
            for entry, client in cases:
                self.assertTrue(registry._entry_matches(entry, client, (name,)), entry)
        self.assertFalse(
            registry._entry_matches({"command": f"{py} -m promptsuite_shield hook claude"}, "claude", ("promptsuite-estimate",))
        )


class ProbeTests(unittest.TestCase):
    def test_failed_probe_never_leaks_a_traceback(self) -> None:
        import subprocess

        from promptsuite import registry

        bad = subprocess.CompletedProcess([], 1, "", "Traceback (most recent call last):\n  boom")
        with mock.patch.object(registry.subprocess, "run", return_value=bad):
            info = registry.probe_cli("compact")
        self.assertNotIn("Traceback", str(info["version"]))
