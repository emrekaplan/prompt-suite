"""Tests for the Copilot sandbox prerequisite report."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from prompt_suite import ops, sandbox


class TestSandboxReport(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "Programs" / "Python").mkdir(parents=True)
        (self.root / "other").mkdir()
        self.py_programs = str(self.root / "Programs" / "Python" / "python.exe")
        self.py_other = str(self.root / "other" / "python.exe")

    def test_interpreter_under_programs_is_readable(self) -> None:
        r = sandbox.sandbox_report(
            env={"LOCALAPPDATA": str(self.root), "PATH": ""}, executable=self.py_programs, settings_path=self.root / "x"
        )
        self.assertTrue(r["interpreter_readable"])
        self.assertEqual(r["warnings"], [])
        self.assertIsNone(r["enabled"])

    def test_interpreter_on_path_is_readable(self) -> None:
        r = sandbox.sandbox_report(
            env={"PATH": str(self.root / "other")}, executable=self.py_other, settings_path=self.root / "x"
        )
        self.assertTrue(r["interpreter_readable"])

    def test_unreadable_interpreter_and_missing_dirs_warn(self) -> None:
        missing = str(self.root / "gone")
        env = {"PATH": os.pathsep.join([missing, '"' + missing + '"', " "]), "PYTHONPATH": missing}
        r = sandbox.sandbox_report(env=env, executable=self.py_other, settings_path=self.root / "x")
        self.assertFalse(r["interpreter_readable"])
        self.assertEqual(r["missing_dirs"], [missing])
        self.assertEqual(len(r["warnings"]), 2)
        self.assertIn("0x80070002", r["warnings"][1])

    def test_many_missing_dirs_are_truncated(self) -> None:
        env = {"PATH": os.pathsep.join(str(self.root / f"m{i}") for i in range(8))}
        r = sandbox.sandbox_report(env=env, executable=self.py_other, settings_path=self.root / "x")
        self.assertIn("...", r["warnings"][-1])

    def test_sandbox_disabled_silences_warnings(self) -> None:
        settings = self.root / "settings.json"
        settings.write_text(json.dumps({"sandbox": {"enabled": False}}), encoding="utf-8")
        env = {"PATH": str(self.root / "gone")}
        r = sandbox.sandbox_report(env=env, executable=self.py_other, settings_path=settings)
        self.assertIs(r["enabled"], False)
        self.assertEqual(r["warnings"], [])

    def test_sandbox_enabled_parsing(self) -> None:
        s = self.root / "s.json"
        s.write_text(json.dumps({"sandbox.enabled": True}), encoding="utf-8")
        self.assertIs(sandbox.sandbox_enabled(s), True)
        s.write_text(json.dumps({"sandbox": {"enabled": "yes"}}), encoding="utf-8")
        self.assertIsNone(sandbox.sandbox_enabled(s))
        s.write_text("[1]", encoding="utf-8")
        self.assertIsNone(sandbox.sandbox_enabled(s))
        s.write_text("{bad", encoding="utf-8")
        self.assertIsNone(sandbox.sandbox_enabled(s))
        self.assertIsNone(sandbox.sandbox_enabled(self.root / "nope.json"))

    def test_defaults_use_process_environment(self) -> None:
        with mock.patch.dict(os.environ, {"PATH": str(self.root / "gone")}):
            r = sandbox.sandbox_report(settings_path=self.root / "x")
        self.assertEqual(r["missing_dirs"], [str(self.root / "gone")])

    def test_doctor_includes_report_and_warns_only_on_windows(self) -> None:
        fake = {"enabled": None, "interpreter": "x", "interpreter_readable": False, "missing_dirs": [], "warnings": ["W!"]}
        for platform, expect in (("win32", True), ("linux", False)):
            with mock.patch.object(ops.sandbox, "sandbox_report", return_value=fake), mock.patch.object(
                ops, "sys", types.SimpleNamespace(platform=platform, version_info=sys.version_info)
            ):
                _, report = ops.run_doctor([])
            self.assertEqual(report["environment"]["copilot_sandbox"], fake)
            self.assertEqual("W!" in report["warnings"], expect)


if __name__ == "__main__":
    unittest.main()
