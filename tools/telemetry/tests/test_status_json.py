"""`promptsuite-telemetry status --json` and `doctor --json`."""

import io
import json
from contextlib import redirect_stdout
from unittest import mock

from support import HomeCase

from promptsuite_telemetry import cli


class TestStatusJson(HomeCase):
    def _run(self, argv):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli.main(argv)
        return rc, out.getvalue()

    def test_status_json(self):
        rc, out = self._run(["status", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(set(data), {"recording", "storage", "sqlite_available", "summary_formats"})
        self.assertIsInstance(data["recording"], bool)
        rc, out = self._run(["status"])
        self.assertIn("recording:", out)

    def test_doctor_json_missing_db_warns(self):
        rc, out = self._run(["doctor", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertTrue(any(c["level"] == "warn" for c in data["checks"]))
        self.assertTrue(any(c["level"] == "ok" for c in data["checks"]))

    def test_doctor_json_info_lines(self):
        def fake(_factory):
            print("promptsuite-telemetry home: /x")
            print("ok   fine")
        with mock.patch("promptsuite_telemetry.report.doctor", fake):
            rc, out = self._run(["doctor", "--json"])
        data = json.loads(out)
        self.assertTrue(data["ok"])
        self.assertEqual(data["checks"][0]["level"], "info")
