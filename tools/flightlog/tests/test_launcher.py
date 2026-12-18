"""Tests for the vendored hook launcher helper."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from promptsuite_flightlog import launcher

NAME = "promptsuite-flightlog"
MODULE = "promptsuite_flightlog"


class LauncherTests(unittest.TestCase):
    def test_python_exe_and_py_cmd(self) -> None:
        exe, args = launcher.exec_hook(MODULE, "claude")
        self.assertTrue(os.path.isabs(exe))
        self.assertEqual(args, ["-m", MODULE, "hook", "claude"])
        self.assertEqual(launcher.module_argv(MODULE, "x")[1:], ["-m", MODULE, "x"])
        with mock.patch.object(launcher.sys, "executable", ""), mock.patch.object(launcher.os, "name", "posix"):
            self.assertEqual(launcher.python_exe(), "python3")
        with mock.patch.object(launcher.sys, "executable", ""), mock.patch.object(launcher.os, "name", "nt"):
            self.assertEqual(launcher.python_exe(), "python")
        with mock.patch.object(launcher.os, "name", "nt"), mock.patch.object(launcher, "python_exe", return_value="C:\\Py 3\\python.exe"):
            cmd = launcher.py_cmd(MODULE, "status", "a b")
            self.assertTrue(cmd.startswith("& 'C:\\Py 3\\python.exe'"))
            self.assertIn("'a b'", cmd)
        with mock.patch.object(launcher.os, "name", "posix"), mock.patch.object(launcher.sys, "executable", "/usr/bin/python3"):
            self.assertIn("-m promptsuite_flightlog status", launcher.localize("python -m promptsuite_flightlog status"))

    def test_classify_and_dead_interpreters(self) -> None:
        exe, args = launcher.exec_hook(MODULE, "claude")
        cur = {"command": exe, "args": args}
        shell_new = {"command": f"{exe} -m {MODULE} hook claude"}
        self.assertEqual(launcher.classify_hook(cur, "claude", MODULE), "current")
        self.assertEqual(launcher.classify_hook(shell_new, "claude", MODULE), "current")
        self.assertIsNone(launcher.classify_hook({"command": "other", "args": ["hook", "claude"]}, "claude", MODULE))
        self.assertIsNone(launcher.classify_hook({"command": f"/x/bin/{NAME} hook claude"}, "claude", MODULE))
        self.assertIsNone(launcher.classify_hook("nope", "claude", MODULE))
        self.assertIsNone(launcher.classify_hook({"exec": exe, "args": args}, "copilot", MODULE))
        self.assertIsNone(launcher.classify_hook({"exec": "/usr/bin/ruby", "args": ["-m", MODULE, "hook", "copilot"]}, "copilot", MODULE))

        with tempfile.TemporaryDirectory() as td:
            gone = os.path.join(td, "gone", "python.exe")
            path = os.path.join(td, "h.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "hooks": {
                            "x": [
                                {"exec": gone, "args": ["-m", MODULE]},
                                {"exec": gone, "args": ["-m", MODULE]},
                                {"exec": sys.executable, "args": []},
                                {"command": f"{gone} -m {MODULE} statusline"},
                            ]
                        }
                    },
                    f,
                )
            self.assertEqual(launcher.dead_interpreters(path, os.path.join(td, "missing.json")), [gone])

    def test_shell_join_quotes_spaces(self) -> None:
        with mock.patch.object(launcher.os, "name", "posix"):
            self.assertTrue(launcher.shell_join(["a b", "-m", "x"]).startswith("'a b'"))
        with mock.patch.object(launcher.os, "name", "nt"):
            self.assertTrue(launcher.shell_join(["a b", "-m", "x"]).startswith('"a b"'))

    def test_windows_copilot_hooks(self) -> None:
        with mock.patch.object(launcher.os, "name", "nt"):
            self.assertTrue(launcher.use_powershell())
            e = launcher.copilot_hook_entry(MODULE, "preToolUse")
            self.assertEqual(launcher.classify_hook(e, "copilot", MODULE), "current")
        with mock.patch.object(launcher.os, "name", "posix"):
            self.assertFalse(launcher.use_powershell())
            e = launcher.copilot_hook_entry(MODULE, "preToolUse", timeout=9)
            self.assertEqual(e["timeoutSec"], 9)

        exe, args = launcher.exec_hook(MODULE, "copilot", "preToolUse")
        hooks = {
            "preToolUse": [{"type": "command", "exec": exe, "args": args}],
            "sessionStart": [{"type": "command", "powershell": "Write-Host hi"}],
            "bad": "weird",
        }
        with mock.patch.object(launcher, "use_powershell", return_value=False):
            self.assertFalse(launcher.modernize_copilot_entry({"exec": exe, "args": args}, MODULE))
        with mock.patch.object(launcher, "use_powershell", return_value=True):
            self.assertFalse(launcher.modernize_copilot_entry("x", MODULE))
            self.assertFalse(launcher.modernize_copilot_entry({"exec": exe, "args": ["-m", "other"]}, MODULE))
            self.assertEqual(launcher.modernize_hooks_map("x", "copilot", MODULE), [])
            self.assertEqual(launcher.modernize_hooks_map(hooks, "claude", MODULE), [])
            self.assertEqual(launcher.modernize_hooks_map(hooks, "copilot", MODULE), ["preToolUse"])
            self.assertEqual(launcher.modernize_hooks_map(hooks, "copilot", MODULE), [])

        gone = os.path.join(tempfile.gettempdir(), "gone dir", "python.exe")
        with tempfile.TemporaryDirectory() as d:
            alive = os.path.join(d, "python.exe")
            open(alive, "w").close()
            cfg = os.path.join(d, "h.json")
            with open(cfg, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "hooks": {
                            "a": [{"powershell": launcher.ps_command(gone, ["-m", "x"])}],
                            "b": [{"powershell": launcher.ps_command(alive, ["-m", "x"])}],
                            "c": [{"powershell": "Write-Host hi"}],
                            "d": [{"powershell": launcher.ps_command(gone, ["-m", "x"])}],
                        }
                    },
                    f,
                )
            self.assertEqual(launcher.dead_interpreters(cfg), [gone])
