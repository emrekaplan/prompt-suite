"""The hook launcher: `<absolute python> -m MODULE` and dead interpreters."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from promptsuite_telemetry import launcher

NAME = "promptsuite-telemetry"
MODULE = "promptsuite_telemetry"


class LauncherTests(unittest.TestCase):
    def test_hooks_use_absolute_python_and_module(self) -> None:
        exe, args = launcher.exec_hook(MODULE, "claude")
        self.assertTrue(os.path.isabs(exe))
        self.assertEqual(args, ["-m", MODULE, "hook", "claude"])
        self.assertEqual(launcher.module_argv(MODULE, "x")[1:], ["-m", MODULE, "x"])
        self.assertNotIn(".exe", " ".join(args))

    def test_classify(self) -> None:
        exe, args = launcher.exec_hook(MODULE, "claude")
        cur = {"command": exe, "args": args}
        shell_new = {"command": f"{exe} -m {MODULE} hook claude"}
        c = lambda h, client="claude": launcher.classify_hook(h, client, MODULE)  # noqa: E731
        self.assertEqual((c(cur), c(shell_new)), ("current", "current"))
        self.assertIsNone(c({"command": "other", "args": ["hook", "claude"]}))
        self.assertIsNone(c({"command": f"/x/bin/{NAME} hook claude"}))  # a console-script name is not ours
        self.assertIsNone(c("nope"))
        self.assertIsNone(c({"exec": exe, "args": args}, "copilot"))

    def test_dead_interpreters(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gone = os.path.join(td, "gone", "python.exe")
            path = os.path.join(td, "h.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"hooks": {"x": [
                    {"exec": gone, "args": ["-m", MODULE]},
                    {"exec": sys.executable, "args": []},
                    {"command": f"{gone} -m {MODULE} statusline"},  # shell string: not checked
                ]}}, f)
            self.assertEqual(launcher.dead_interpreters(path, os.path.join(td, "missing.json")), [gone])

    def test_shell_join_quotes_spaces(self) -> None:
        self.assertIn(" ", launcher.shell_join(["a b", "-m", "x"]))
        self.assertTrue(launcher.shell_join(["a b", "-m", "x"]).startswith(('"a b"', "'a b'")))


class WindowsCopilotHookTests(unittest.TestCase):
    """On Windows the Copilot CLI hook uses the documented `powershell` field."""

    def _win(self, on: bool):
        return mock.patch.object(launcher, "use_powershell", return_value=on)

    def test_use_powershell_follows_os(self) -> None:
        with mock.patch.object(launcher.os, "name", "nt"):
            self.assertTrue(launcher.use_powershell())
        with mock.patch.object(launcher.os, "name", "posix"):
            self.assertFalse(launcher.use_powershell())

    def test_ps_command_quotes_path_and_args(self) -> None:
        cmd = launcher.ps_command("C:\\O'Brien\\Py 3\\python.exe", ["-m", "mod", "a b"])
        self.assertEqual(cmd, "& 'C:\\O''Brien\\Py 3\\python.exe' -m mod 'a b'")

    def test_entry_forms(self) -> None:
        with self._win(True):
            e = launcher.copilot_hook_entry(MODULE, "preToolUse")
        self.assertEqual(set(e), {"type", "powershell", "timeoutSec"})
        self.assertTrue(e["powershell"].startswith("& '"))
        self.assertTrue(e["powershell"].endswith(f"-m {MODULE} hook copilot preToolUse"))
        with self._win(False):
            e = launcher.copilot_hook_entry(MODULE, "preToolUse", timeout=9)
        self.assertEqual((e["args"][-2:], e["timeoutSec"]), (["copilot", "preToolUse"], 9))
        self.assertNotIn("powershell", e)

    def test_powershell_entry_is_ours_and_current(self) -> None:
        with self._win(True):
            e = launcher.copilot_hook_entry(MODULE, "preToolUse")
        self.assertEqual(launcher.classify_hook(e, "copilot", MODULE), "current")

    def test_modernize_converts_exec_form_only_on_windows(self) -> None:
        exe, args = launcher.exec_hook(MODULE, "copilot", "preToolUse")
        entry = {"type": "command", "exec": exe, "args": args, "timeoutSec": 7}
        with self._win(False):
            self.assertFalse(launcher.modernize_copilot_entry(dict(entry), MODULE))
        with self._win(True):
            self.assertFalse(launcher.modernize_copilot_entry("x", MODULE))
            self.assertFalse(launcher.modernize_copilot_entry({"exec": exe, "args": ["-m", "other"]}, MODULE))
            h = dict(entry)
            self.assertTrue(launcher.modernize_copilot_entry(h, MODULE))
            self.assertNotIn("exec", h)
            self.assertEqual(h["timeoutSec"], 7)
            self.assertFalse(launcher.modernize_copilot_entry(h, MODULE))

    def test_modernize_hooks_map_converts_exec_entries_on_windows(self) -> None:
        exe, args = launcher.exec_hook(MODULE, "copilot", "preToolUse")
        hooks = {
            "preToolUse": [{"type": "command", "exec": exe, "args": args}],
            "sessionStart": [{"type": "command", "powershell": "Write-Host hi"}],
            "bad": "weird",
        }
        with self._win(True):
            changed = launcher.modernize_hooks_map(hooks, "copilot", MODULE)
            self.assertEqual(launcher.modernize_hooks_map(hooks, "copilot", MODULE), [])  # idempotent
            self.assertEqual(launcher.modernize_hooks_map("x", "copilot", MODULE), [])
            self.assertEqual(launcher.modernize_hooks_map(hooks, "claude", MODULE), [])
        self.assertEqual(changed, ["preToolUse"])
        self.assertNotIn("exec", hooks["preToolUse"][0])
        self.assertTrue(hooks["preToolUse"][0]["powershell"].endswith(f"-m {MODULE} hook copilot preToolUse"))

    def test_dead_interpreter_in_powershell_string(self) -> None:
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


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
