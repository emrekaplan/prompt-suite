"""Integration tests for PromptSuite Flightlog wiring inside PromptSuite."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from promptsuite import paths, registry, runner
from promptsuite.control import activity, data, jobs, page

_FLIGHTLOG_SCHEMA = """
CREATE TABLE flights (
  flight_id   TEXT PRIMARY KEY,
  client      TEXT NOT NULL,
  repo        TEXT,
  branch      TEXT,
  username    TEXT,
  started_at  TEXT NOT NULL,
  ended_at    TEXT NOT NULL,
  event_count INTEGER NOT NULL DEFAULT 0,
  tool_count  INTEGER NOT NULL DEFAULT 0,
  error_count INTEGER NOT NULL DEFAULT 0,
  status      TEXT NOT NULL DEFAULT 'open',
  pinned      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE events (
  seq          INTEGER PRIMARY KEY,
  segment      TEXT NOT NULL,
  event_id     TEXT NOT NULL UNIQUE,
  flight_id    TEXT NOT NULL,
  ts           TEXT NOT NULL,
  client       TEXT NOT NULL,
  kind         TEXT NOT NULL,
  actor        TEXT NOT NULL,
  repo         TEXT,
  tool_name    TEXT,
  status       TEXT,
  summary      TEXT,
  search_text  TEXT,
  tags_json    TEXT,
  payload_hash TEXT NOT NULL,
  event_hash   TEXT NOT NULL,
  chain_hash   TEXT NOT NULL
);
"""


def _write_flightlog_db(db_file: Path, *, with_rows: bool = True) -> None:
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_file))
    try:
        conn.executescript(_FLIGHTLOG_SCHEMA)
        if with_rows:
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            conn.execute(
                """INSERT INTO flights
                   (flight_id, client, repo, branch, username, started_at, ended_at, event_count, tool_count, error_count, status, pinned)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                ("flight-open-1", "claude-code", "demo", "main", "dev", now, now, 3, 1, 1, "open", 1),
            )
            conn.execute(
                """INSERT INTO flights
                   (flight_id, client, repo, branch, username, started_at, ended_at, event_count, tool_count, error_count, status, pinned)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                ("system", "flightlog", None, None, None, now, now, 1, 0, 0, "open", 0),
            )
            events = [
                (1, "seg-000001.jsonl", "ev1", "flight-open-1", now, "claude-code", "user_prompt", "user", None, None),
                (2, "seg-000001.jsonl", "ev2", "flight-open-1", now, "claude-code", "tool_post", "tool", "Write", "ok"),
                (3, "seg-000001.jsonl", "ev3", "flight-open-1", now, "claude-code", "tool_error", "tool", "Bash", "error"),
            ]
            for seq, seg, eid, fid, ts, client, kind, actor, tname, status in events:
                conn.execute(
                    """INSERT INTO events
                       (seq, segment, event_id, flight_id, ts, client, kind, actor, repo, tool_name, status,
                        summary, search_text, tags_json, payload_hash, event_hash, chain_hash)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'demo', ?, ?, 'sum', 'txt', '[]', 'p', 'e', 'c')""",
                    (seq, seg, eid, fid, ts, client, kind, actor, tname, status),
                )
        conn.commit()
    finally:
        conn.close()


class TestFlightlogIntegration(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.env = {
            "HOME": str(self.root / "home"),
            "USERPROFILE": str(self.root / "home"),
            "XDG_DATA_HOME": str(self.root / "xdg"),
            "CLAUDE_CONFIG_DIR": str(self.root / "claude"),
            "COPILOT_HOME": str(self.root / "copilot"),
            "PROMPTSUITE_HOME": str(self.root / "suite"),
            "PROMPTSUITE_TELEMETRY_HOME": str(self.root / "tel"),
            "PROMPTSUITE_COMPACT_HOME": str(self.root / "cmp"),
            "PROMPTSUITE_LIBRARY_HOME": str(self.root / "lib"),
            "PROMPTSUITE_SHIELD_HOME": str(self.root / "shield"),
            "PROMPTSUITE_ESTIMATE_HOME": str(self.root / "est"),
            "PROMPTSUITE_FLIGHTLOG_HOME": str(self.root / "fl"),
        }
        patcher = mock.patch.dict(os.environ, self.env, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_paths_and_bundle_detection(self) -> None:
        self.assertEqual(paths.flightlog_home(), self.root / "fl")
        with mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG_HOME": ""}):
            default = paths.flightlog_home()
            self.assertTrue(str(default).endswith("promptsuite-flightlog"))

        bundle_dir = self.root / "bundle"
        bundle_dir.mkdir()
        (bundle_dir / "promptsuite_flightlog-1.3.0-py3-none-any.whl").write_text("", encoding="utf-8")
        self.assertTrue(paths.is_bundle_dir(bundle_dir))

    def test_inspect_flightlog_missing_and_corrupt_and_populated(self) -> None:
        with mock.patch("promptsuite.registry.probe_cli", return_value={"installed": False, "path": None, "version": None}):
            res = registry.inspect_flightlog()
        self.assertEqual(res["tool"], "flightlog")
        self.assertFalse(res["installed"])
        self.assertFalse(res["enabled"])
        self.assertEqual(res["events_count"], 0)
        self.assertEqual(res["flights_count"], 0)
        self.assertEqual(res["pinned_count"], 0)

        fl_home = self.root / "fl"
        fl_home.mkdir(parents=True, exist_ok=True)
        (fl_home / "config.json").write_text("{broken", encoding="utf-8")
        db_file = fl_home / "index.db"
        db_file.write_text("not sqlite", encoding="utf-8")
        with mock.patch("promptsuite.registry.probe_cli", return_value={"installed": True, "path": "x", "version": "1.3.0"}):
            corrupt_res = registry.inspect_flightlog()
        self.assertTrue(corrupt_res["issues"])
        self.assertEqual(corrupt_res["events_count"], 0)

        # Missing schema tables still handled gracefully
        db_file.unlink()
        conn = sqlite3.connect(str(db_file))
        conn.execute("CREATE TABLE dummy (x INT)")
        conn.close()
        self.assertIsNone(registry._flightlog_counts(db_file))

        # Populate valid config, pins, index.db, and hooks
        (fl_home / "config.json").write_text(
            json.dumps({"enabled": True, "preset": "forensic", "fail_closed": True}),
            encoding="utf-8",
        )
        (fl_home / "pins.json").write_text(json.dumps({"flights": {"flight-open-1": {}}, "tags": {}}), encoding="utf-8")
        db_file.unlink()
        _write_flightlog_db(db_file, with_rows=True)
        with mock.patch("promptsuite.registry.probe_cli", return_value={"installed": True, "path": "x", "version": "1.3.0"}):
            ok_res = registry.inspect_flightlog()
        self.assertTrue(ok_res["enabled"])
        self.assertEqual(ok_res["preset"], "forensic")
        self.assertTrue(ok_res["fail_closed"])
        self.assertEqual(ok_res["events_count"], 3)
        self.assertEqual(ok_res["flights_count"], 1)
        self.assertEqual(ok_res["pinned_count"], 1)

    def test_control_data_activity_page_jobs_and_runner(self) -> None:
        fl_home = self.root / "fl"
        db_file = fl_home / "index.db"
        mod_off = {
            "tool": "flightlog",
            "installed": False,
            "enabled": False,
            "preset": "standard",
            "fail_closed": False,
            "pinned_count": 0,
            "events_count": 0,
        }
        empty_d = data._collect_flightlog(7, mod_off)
        self.assertFalse(empty_d["available"])

        # Corrupt / wrong-schema index.db
        fl_home.mkdir(parents=True, exist_ok=True)
        db_file.write_text("corrupt", encoding="utf-8")
        with mock.patch("promptsuite.control.data._ro_connect", return_value=None):
            self.assertFalse(data._collect_flightlog(7, mod_off)["available"])
        db_file.unlink()
        conn = sqlite3.connect(str(db_file))
        conn.execute("CREATE TABLE other (x INT)")
        conn.close()
        self.assertFalse(data._collect_flightlog(7, mod_off)["available"])

        db_file.unlink()
        _write_flightlog_db(db_file, with_rows=True)
        mod_on = {**mod_off, "installed": True, "enabled": True, "preset": "forensic", "fail_closed": True}
        d = data._collect_flightlog(7, mod_on)
        self.assertTrue(d["available"])
        self.assertEqual(d["events"], 3)
        self.assertEqual(d["flights"], 1)
        self.assertEqual(d["pinned_flights"], 1)
        self.assertEqual(d["errors"], 1)
        self.assertEqual(d["by_kind"], {"tool_error": 1, "tool_post": 1, "user_prompt": 1})

        act = activity.collect_activity(hours=24)
        self.assertTrue(any(row["tool"] == "flightlog" for row in act["in_flight"]))
        self.assertTrue(any(row["tool"] == "flightlog" for row in act["feed"]))

        # Page rendering: empty card + populated card + _tool_card states
        self.assertIn("No PromptSuite Flightlog events", page._render_flightlog_kinds({"by_kind": {}}))
        self.assertIn("tool_error", page._render_flightlog_kinds(d))
        self.assertIn("Not Installed", page._tool_card("flightlog", mod_off))
        self.assertIn("Installed (Off)", page._tool_card("flightlog", {**mod_off, "installed": True}))
        self.assertIn("Active", page._tool_card("flightlog", {**mod_on, "version": "1.3.0"}))

        with mock.patch("promptsuite.registry.probe_cli", return_value={"installed": True, "path": "x", "version": "1.3.0"}):
            payload = data.collect_dashboard_payload(days=7)
        html_out = page.render_html(payload)
        self.assertIn("Flightlog", html_out)
        self.assertIn("fl-events", html_out)
        self.assertEqual(payload["windows"]["7"]["kpis"]["flightlog_events"], 3)
        self.assertEqual(payload["windows"]["7"]["kpis"]["flightlog_flights"], 1)

        # Jobs config fields
        with (
            mock.patch("promptsuite.registry.tool_installed", return_value=True),
            mock.patch("promptsuite.registry.tool_argv", return_value=["python", "-m", "promptsuite_flightlog"]),
        ):
            self.assertEqual(
                jobs.build_command("config", {"key": "flightlog.preset", "value": "forensic"})[-3:],
                ["config", "preset", "forensic"],
            )
            self.assertEqual(
                jobs.build_command("config", {"key": "flightlog.fail_closed", "value": "on"})[-3:],
                ["config", "fail-closed", "on"],
            )
            self.assertEqual(
                jobs.build_command("config", {"key": "flightlog.retention_max_mb", "value": "250"})[-4:],
                ["config", "retention", "--max-mb", "250"],
            )
            self.assertEqual(
                jobs.build_command("config", {"key": "flightlog.retention_max_days", "value": "30"})[-4:],
                ["config", "retention", "--max-days", "30"],
            )

        # Runner read-only / mutating flags
        self.assertTrue(runner.is_read_only(["flights"]))
        self.assertTrue(runner.is_read_only(["report"]))
        self.assertFalse(runner.is_read_only(["report", "-o", "out.md"]))
        self.assertTrue(runner.is_read_only(["verify-bundle", "a.zip"]))
        self.assertTrue(runner.is_read_only(["anchor", "show"]))
        self.assertFalse(runner.is_read_only(["anchor", "now"]))
