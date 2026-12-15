import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)

from promptsuite_telemetry import claude, copilot, db


class EdgeCaseTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", isolation_level=None)
        db.init_db(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_database_helpers_handle_errors_and_timestamp_variants(self):
        with mock.patch.object(db, "ensure_dirs", side_effect=OSError("read-only")):
            self.assertIsNone(db.hash_salt())
            db.log_error("unavailable")

        with mock.patch.object(db.os, "chmod", side_effect=OSError("denied")):
            db.secure_files()

        self.assertIsNone(db.to_ns("not-a-timestamp"))
        self.assertIsNone(db.to_ns(True))
        self.assertEqual(db.to_ns([1, 2]), 1_000_000_002)
        self.assertEqual(db.to_ns(1_700_000_000_000), 1_700_000_000_000_000_000)
        self.assertIsNone(db.ms_between(None, db.now_iso()))
        with self.assertRaisesRegex(ValueError, "not a timestamp"):
            db.add_seconds("bad", 1)

    def test_config_capture_mode_and_transaction_rollback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home = Path(temp_dir)
            (home / "config.json").write_text('{"capture":"off"}')
            with mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_HOME": str(home)}, clear=True):
                self.assertEqual(db.capture_mode(), "off")
                (home / "config.json").write_text("invalid")
                self.assertEqual(db.capture_mode(), "preview")
                os.environ["PROMPTSUITE_TELEMETRY_CAPTURE"] = "invalid"
                self.assertEqual(db.capture_mode(), "preview")
                os.environ["PROMPTSUITE_TELEMETRY_CAPTURE"] = "off"
                self.assertEqual(db.capture_mode(), "off")

        with self.assertRaisesRegex(RuntimeError, "rollback"):
            with db.tx(self.conn):
                self.conn.execute("INSERT INTO meta(key,value) VALUES('temporary','value')")
                raise RuntimeError("rollback")
        self.assertIsNone(self.conn.execute(
            "SELECT value FROM meta WHERE key='temporary'"
        ).fetchone())

    def test_connect_without_creation_and_missing_prompt_are_safe(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            missing = str(Path(temp_dir) / "missing.db")
            with mock.patch.object(db, "db_path", return_value=missing):
                with self.assertRaises(FileNotFoundError):
                    db.connect(create=False)

        self.assertFalse(db._needs_init(self.conn))
        self.conn.execute("PRAGMA user_version=1")
        self.assertTrue(db._needs_init(self.conn))
        db.init_db(self.conn)
        self.assertIsNone(claude._current_prompt(self.conn, "missing"))
        claude.finalize(self.conn, "missing")

    def test_git_pointer_and_missing_head(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            repo = Path(temp_dir) / "repo"
            gitdir = Path(temp_dir) / "metadata"
            repo.mkdir()
            gitdir.mkdir()
            (repo / ".git").write_text("gitdir: ../metadata\n")
            head = gitdir / "HEAD"
            head.write_text("ref: refs/remotes/origin/feature/topic\n")
            self.assertEqual(claude.git_info(str(repo)), ("repo", "topic"))
            head.unlink()
            self.assertEqual(claude.git_info(str(repo)), ("repo", None))

    def test_prompt_timestamp_falls_back_to_earliest_and_stop_uses_current(self):
        db.upsert_session(self.conn, "s", claude.CLIENT)
        for prompt_id, started in (
            ("older", "2026-01-01T00:00:00.000Z"),
            ("newer", "2026-01-02T00:00:00.000Z"),
        ):
            self.conn.execute(
                "INSERT INTO prompts(prompt_id,session_id,client,started_at) "
                "VALUES(?,?,?,?)",
                (prompt_id, "s", claude.CLIENT, started),
            )
        self.assertEqual(
            claude.prompt_for_ts(self.conn, "s", "2025-12-31T00:00:00.000Z"),
            "older",
        )
        self.assertIsNone(claude.prompt_for_ts(self.conn, "absent", None))

        with tempfile.TemporaryDirectory() as temp_dir:
            transcript = Path(temp_dir) / "empty.jsonl"
            transcript.write_text("")
            claude._on_stop(self.conn, {}, "s", str(transcript), True)
        row = self.conn.execute(
            "SELECT status, ended_at FROM prompts WHERE prompt_id='newer'"
        ).fetchone()
        self.assertEqual(row[0], "open")
        self.assertIsNone(row[1])  # a subagent stop with no calls must not invent an end time

    def test_transcript_retry_waits_for_a_late_file(self):
        clock = iter((0.0, 0.0, 0.3))
        with tempfile.TemporaryDirectory() as temp_dir:
            missing = str(Path(temp_dir) / "late.jsonl")
            with mock.patch(
                "promptsuite_telemetry.claude.time.monotonic",
                side_effect=lambda: next(clock),
            ), mock.patch("promptsuite_telemetry.claude.time.sleep") as sleep:
                self.assertEqual(
                    claude.ingest_transcript(self.conn, missing, retry_s=0.25),
                    set(),
                )
            sleep.assert_called_once_with(0.25)

    def test_copilot_span_shapes_and_root_mismatch(self):
        span = {
            "context": {"trace_id": "a" * 32, "span_id": "b" * 16},
            "parentSpanContext": {"spanId": "c" * 16},
            "name": "chat completion",
            "start_time": [1, 2],
            "status": {"code": 2},
            "attributes": [{"key": "model", "value": {"stringValue": "m"}}],
        }
        normalized = copilot.normalize_span(span)
        self.assertEqual(normalized["parent"], "c" * 16)
        self.assertTrue(normalized["error"])
        self.assertEqual(normalized["attrs"]["model"], "m")
        self.assertIsNone(copilot.normalize_span({}))

        counters = {"unknown": 0}
        found = list(copilot.iter_spans([
            span,
            {"resourceSpans": [{"scopeSpans": [{"spans": [{}, span]}]}]},
            {"resourceLogs": []},
            "unknown",
        ], counters))
        self.assertEqual(len(found), 2)
        self.assertEqual(counters["unknown"], 2)
        self.assertEqual(copilot._op({"attrs": {}, "name": "chat request"}), "chat")
        self.assertIsNone(copilot._op({"attrs": {}, "name": "other request"}))
        self.assertEqual(copilot.client_for("/tmp/VSCODE-export.jsonl"), copilot.VSCODE)

        with mock.patch.object(db, "log_error") as log_error:
            pid = copilot._ensure_trace(
                self.conn, "trace", copilot.CLI, None, db.now_iso()
            )
            self.conn.execute(
                "INSERT INTO otel_roots(trace_id,input_tokens,output_tokens) VALUES('trace',99,9)"
            )
            db.upsert_call(self.conn, {
                "call_key": "trace:call",
                "prompt_id": pid,
                "client": copilot.CLI,
                "input_tokens": 1,
            })
            db.recompute_prompt(self.conn, pid)
            copilot._crosscheck(self.conn, pid)
        log_error.assert_called_once()


if __name__ == "__main__":
    unittest.main()
