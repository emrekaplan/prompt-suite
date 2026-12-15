"""Username (who ran the prompt) and its timestamp: capture, override, migration, reports."""
import json
import os
import sqlite3
from unittest import mock

import recording_on  # noqa: F401
from test_manage import DataCase

from promptsuite_telemetry import claude, db, jsonl_store, manage, report


def user_env(name=None):
    """Set or unset PROMPTSUITE_TELEMETRY_USER only. Never clear the rest of the environment: on Windows that
    drops SYSTEMROOT, USERPROFILE and PATH, which breaks git and the data-directory lookup."""
    return mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_USER": name or ""})  # "" counts as unset


class CurrentUserTests(DataCase):
    def test_override_wins_and_is_trimmed(self):
        with user_env("  alice@example.com  "), mock.patch("getpass.getuser", return_value="os-login"):
            self.assertEqual(db.current_user(), "alice@example.com")

    def test_override_is_length_capped(self):
        with user_env("x" * 500):
            self.assertEqual(len(db.current_user()), 200)

    def test_falls_back_to_os_login(self):
        with user_env(), mock.patch("getpass.getuser", return_value="os-login"):
            self.assertEqual(db.current_user(), "os-login")
        with user_env("   "), mock.patch("getpass.getuser", return_value="os-login"):
            self.assertEqual(db.current_user(), "os-login")

    def test_none_when_no_identity(self):
        with user_env(), mock.patch("getpass.getuser", side_effect=KeyError("uid")):
            self.assertIsNone(db.current_user())
        with user_env(), mock.patch("getpass.getuser", return_value=""):
            self.assertIsNone(db.current_user())


class RecordingTests(DataCase):
    def user(self, sid="s1"):
        return self.conn.execute("SELECT username FROM sessions WHERE session_id=?", (sid,)).fetchone()[0]

    def test_hook_records_user_and_timestamp(self):
        with user_env("bob"):
            claude._on_prompt(self.conn, {"prompt": "hi", "cwd": str(self.tmp)}, "s1")
        row = self.conn.execute("SELECT s.username, p.started_at FROM prompts p JOIN sessions s "
                                "ON s.session_id=p.session_id").fetchone()
        self.assertEqual(row[0], "bob")
        self.assertRegex(row[1], r"^\d{4}-\d\d-\d\dT")

    def test_first_user_of_a_session_wins(self):
        with user_env("bob"):
            db.upsert_session(self.conn, "s1", "claude-code")
        with user_env("mallory"):
            db.upsert_session(self.conn, "s1", "claude-code")
        self.assertEqual(self.user(), "bob")

    def test_late_username_fills_a_null(self):
        db.upsert_session(self.conn, "s1", "claude-code", username="")
        self.assertIsNone(self.user())
        db.upsert_session(self.conn, "s1", "claude-code", username="carol")
        self.assertEqual(self.user(), "carol")

    def test_view_stats_tail_show_timeline_export(self):
        with user_env("dana"):
            self.prompt("p1", "2026-12-01T10:00:00.000Z")
        db.upsert_session(self.conn, "s2", "claude-code", username="")
        self.conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, status) "
                          "VALUES ('p2','s2','claude-code','2026-12-01T11:00:00.000Z','done')")
        self.assertEqual(self.conn.execute("SELECT username FROM v_prompts WHERE prompt_id='p1'").fetchone()[0],
                         "dana")
        rc, out, _ = self.cli(["stats", "--by", "user", "--days", "3650"])
        self.assertIn("dana", out)
        self.assertIn("(unknown)", out)
        rc, out, _ = self.cli(["tail"])
        self.assertIn("dana", out)
        self.assertIn("user", out.splitlines()[0])
        self.assertIn("user     dana", manage.format_detail(manage.prompt_detail(self.conn, "p1")))
        self.assertEqual(report.session_timeline(self.conn, "s1")["session"]["username"], "dana")
        cols, rows = manage.export_rows(self.conn)
        self.assertEqual({r[cols.index("username")] for r in rows}, {"dana", None})


class MigrationTests(DataCase):
    def test_old_database_gains_column_and_stays_unknown(self):
        self.conn.execute("INSERT INTO sessions (session_id, client, started_at) VALUES ('old','claude-code','2026-01-01')")
        self.conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, status) "
                          "VALUES ('po','old','claude-code','2026-01-01','done')")
        self.conn.close()
        raw = sqlite3.connect(db.db_path())
        raw.executescript("DROP VIEW v_daily; DROP VIEW v_tool_calls; DROP VIEW v_llm_calls; DROP VIEW v_prompts; "
                          "ALTER TABLE sessions DROP COLUMN username; PRAGMA user_version=10;")
        raw.close()
        self.conn = db.connect()
        self.addCleanup(self.conn.close)  # setUp's cleanup only closes the first connection
        self.assertEqual(self.conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
        self.assertIsNone(self.conn.execute("SELECT username FROM v_prompts WHERE prompt_id='po'").fetchone()[0])
        db.init_db(self.conn)  # idempotent


class JsonlStoreTests(DataCase):
    def test_record_carries_username_and_old_records_stay_unknown(self):
        with user_env("erin"):
            rec = jsonl_store._new_prompt({"prompt": "x", "cwd": str(self.tmp), "transcript_path": "t"}, "s1")
        self.assertEqual(rec["username"], "erin")
        self.assertIn("username", jsonl_store.PROMPT_COLS)
        path = self.tmp / "old.jsonl"
        base = {"client": "claude-code", "started_at": "2026-01-01T00:00:00.000Z"}
        path.write_text("\n".join(json.dumps(r) for r in (
            {**base, "prompt_id": "a", "session_id": "sj", "username": "erin"},
            {**base, "prompt_id": "b", "session_id": "sk"})))
        self.assertEqual(jsonl_store.import_into(self.conn, str(path)), 2)
        names = dict(self.conn.execute("SELECT session_id, username FROM sessions WHERE session_id IN ('sj','sk')"))
        self.assertEqual(names, {"sj": "erin", "sk": None})
