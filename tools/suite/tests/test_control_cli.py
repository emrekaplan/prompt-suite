"""Tests for the `prompt-suite control` subcommand and the removed `dashboard` command."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _helpers import env_for

from prompt_suite import cli
from prompt_suite.control import server


def run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = cli.main(argv)
        except SystemExit as exc:
            rc = int(exc.code or 0)
    return rc, out.getvalue(), err.getvalue()


class TestControlCli(unittest.TestCase):
    def test_dashboard_is_gone(self) -> None:
        rc, _, err = run(["dashboard", "--json"])
        self.assertEqual(rc, 2)
        self.assertIn("invalid choice", err)

    def test_json_snapshot_and_days_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.dict(os.environ, env_for(root), clear=False), mock.patch("shutil.which", return_value=None):
                rc, out, _ = run(["control", "--json", "--days", "14"])
                self.assertEqual(rc, 0)
                self.assertEqual(json.loads(out)["default_days"], 14)
                target = root / "snap.html"
                rc, out, _ = run(["control", "--snapshot", str(target)])
                self.assertEqual(rc, 0)
                self.assertTrue(target.is_file())
                self.assertIn("Mission Control", target.read_text(encoding="utf-8"))
                for bad in ("0", "366"):
                    rc, _, err = run(["control", "--days", bad])
                    self.assertEqual(rc, 2)
                    self.assertIn("--days", err)
                # info output no longer mentions a dashboard file
                rc, out, _ = run(["--info", "--json"])
                self.assertNotIn("dashboard", json.loads(out))
                rc, out, _ = run(["status", "--json"])
                self.assertNotIn("dashboard", json.loads(out))

    def test_mode_flags_reach_the_server(self) -> None:
        cases = (
            ([], "locked"),
            (["--read-only"], "read-only"),
            (["--writable"], "writable"),
        )
        for flags, expected in cases:
            with self.subTest(flags=flags), mock.patch.object(server, "serve_control", return_value=0) as serve:
                rc, _, _ = run(["control", "--port", "1234", "--open", *flags])
                self.assertEqual(rc, 0)
                serve.assert_called_once_with(port=1234, days=7, open_browser=True, mode=expected)
        rc, _, err = run(["control", "--read-only", "--writable"])
        self.assertEqual(rc, 2)

    def test_tui_flag_and_serve_errors(self) -> None:
        with mock.patch("prompt_suite.control.tui.run_tui", return_value=0) as tui_run:
            self.assertEqual(run(["control", "--tui", "--days", "3"])[0], 0)
            tui_run.assert_called_once_with(days=3)
        with mock.patch.object(server, "serve_control", side_effect=OSError("port in use")):
            rc, _, err = run(["control"])
            self.assertEqual(rc, 1)
            self.assertIn("port in use", err)


class TestServeControl(unittest.TestCase):
    def test_serve_control_banner_and_shutdown(self) -> None:
        for mode, needle in (("locked", "Unlock code"), ("read-only", "read-only"), ("writable", "--writable")):
            with self.subTest(mode=mode), mock.patch("webbrowser.open") as opened, mock.patch.object(
                server.ControlServer, "serve_forever", side_effect=KeyboardInterrupt
            ):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = server.serve_control(port=0, days=7, open_browser=True, mode=mode)
                self.assertEqual(rc, 0)
                self.assertIn(needle, buf.getvalue())
                opened.assert_called_once()


if __name__ == "__main__":
    unittest.main()
