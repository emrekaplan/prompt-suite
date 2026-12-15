"""The hook launcher: `<absolute python> -m MODULE`, legacy console-script rewrite, dead interpreters."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

from prompt_telemetry import launcher

NAME = "prompt-telemetry"
MODULE = "prompt_telemetry"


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
        old = {"command": NAME, "args": ["hook", "claude"]}
        shell_old = {"command": f"/x/bin/{NAME} hook claude"}
        shell_new = {"command": f"{exe} -m {MODULE} hook claude"}
        c = lambda h, client="claude": launcher.classify_hook(h, client, NAME, MODULE)  # noqa: E731
        self.assertEqual((c(cur), c(old), c(shell_old), c(shell_new)), ("current", "legacy", "legacy", "current"))
        self.assertIsNone(c({"command": "other", "args": ["hook", "claude"]}))
        self.assertIsNone(c("nope"))
        self.assertIsNone(c({"exec": exe, "args": args}, "copilot"))

    def test_migrate_rewrites_legacy_and_keeps_other_fields(self) -> None:
        hooks = {
            "A": [{"hooks": [{"type": "command", "command": NAME, "args": ["hook", "claude"], "timeout": 9}]}],
            "B": [{"hooks": [{"command": f"/x/bin/{NAME}.exe hook claude"}]}],
            "C": [{"hooks": [{"command": "keep", "args": []}]}],
            "D": "weird",
        }
        changed = launcher.migrate_hooks_map(hooks, "claude", NAME, MODULE)
        self.assertEqual(sorted(changed), ["A", "B"])
        a = hooks["A"][0]["hooks"][0]
        self.assertEqual((a["args"], a["timeout"]), (["-m", MODULE, "hook", "claude"], 9))
        self.assertTrue(os.path.isabs(a["command"]))
        b = hooks["B"][0]["hooks"][0]["command"]
        self.assertIn(f"-m {MODULE} hook claude", b)
        self.assertNotIn("/x/bin", b)
        self.assertEqual(launcher.migrate_hooks_map(hooks, "claude", NAME, MODULE), [])  # idempotent
        self.assertEqual(launcher.migrate_hooks_map("x", "claude", NAME, MODULE), [])

    def test_migrate_copilot_keeps_event_name(self) -> None:
        hooks = {"preToolUse": [{"type": "command", "exec": NAME, "args": ["hook", "copilot", "preToolUse"]}]}
        self.assertEqual(launcher.migrate_hooks_map(hooks, "copilot", NAME, MODULE), ["preToolUse"])
        self.assertEqual(hooks["preToolUse"][0]["args"], ["-m", MODULE, "hook", "copilot", "preToolUse"])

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


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
