"""Tests for the vendored boundedlog helper."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_flightlog import boundedlog


class BoundedLogTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "errors.log"

    def test_append_is_private_single_line_and_capped(self) -> None:
        boundedlog.append_line(self.path, "a\nb\tc " + "x" * 5000)
        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(len(lines[0]), boundedlog.MAX_LINE)
        self.assertTrue(lines[0].startswith("a b c "))
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        with mock.patch("promptsuite_flightlog.boundedlog.sys.platform", "win32"):
            boundedlog.append_line(self.path, "win line")

    def test_file_never_grows_without_bound_and_keeps_newest_lines(self) -> None:
        for i in range(400):
            boundedlog.append_line(self.path, f"line-{i:04d} " + "p" * 90, max_bytes=4096)
        self.assertLessEqual(self.path.stat().st_size, 4096)
        lines = boundedlog.tail_lines(self.path, 3)
        self.assertEqual([ln.split()[0] for ln in lines], ["line-0397", "line-0398", "line-0399"])
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["errors.log"])

    def test_trim_failure_is_swallowed_and_cleans_temp(self) -> None:
        with mock.patch("os.replace", side_effect=OSError("busy")):
            for i in range(20):
                boundedlog.append_line(self.path, f"line-{i} " + "p" * 90, max_bytes=500)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["errors.log"])
        with mock.patch("os.replace", side_effect=OSError("busy")), mock.patch("pathlib.Path.unlink", side_effect=OSError("x")):
            boundedlog._trim(self.path, 100)

    def test_tail_lines_edge_cases(self) -> None:
        self.assertEqual(boundedlog.tail_lines(self.path, 3), [])
        self.path.write_text("one\n\n  \ntwo\nthree\n", encoding="utf-8")
        self.assertEqual(boundedlog.tail_lines(self.path, 2), ["two", "three"])
        self.assertEqual(boundedlog.tail_lines(self.path, 0), [])
        self.path.write_text("".join(f"row-{i:03d}\n" for i in range(200)), encoding="utf-8")
        self.assertEqual(boundedlog.tail_lines(self.path, 50, window=40), ["row-196", "row-197", "row-198", "row-199"])
        self.assertTrue(os.path.exists(self.path))
