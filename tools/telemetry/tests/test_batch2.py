import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)

from promptsuite_telemetry import copilot, db
from promptsuite_telemetry.mcp_server import call_tool


def memory_db():
    conn = sqlite3.connect(":memory:", isolation_level=None)
    db.init_db(conn)
    db.upsert_session(conn, "s1", "claude-code")
    return conn


def add_prompt(conn, pid, started=None):
    conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at) "
                 "VALUES (?, 's1', 'claude-code', ?)", (pid, started or db.now_iso()))


class BudgetedReadTests(unittest.TestCase):
    def test_read_stops_between_chunks_when_budget_expires(self):
        source = io.BytesIO(b"x" * (db.READ_CHUNK_BYTES * 4))
        clock = iter((0.0, 2.0))
        with mock.patch("promptsuite_telemetry.db.time.monotonic", side_effect=lambda: next(clock)):
            data = db._read_available(source, None, deadline=1.0)
        self.assertEqual(len(data), db.READ_CHUNK_BYTES)


class OversizedRecordTests(unittest.TestCase):
    @staticmethod
    def _write_source(path, incomplete_record):
        span = {
            "traceId": "a" * 32,
            "spanId": "b" * 16,
            "name": "chat",
            "startTimeUnixNano": "1800000000000000000",
            "endTimeUnixNano": "1800000000000001000",
            "attributes": {
                "gen_ai.operation.name": "chat",
                "gen_ai.response.model": "claude-sonnet-4.5",
                "gen_ai.usage.input_tokens": 12,
                "gen_ai.usage.output_tokens": 3,
            },
        }
        path.write_bytes(incomplete_record + b"\n" + json.dumps(span).encode() + b"\n")

    def _assert_following_event_imported(self, conn):
        self.assertEqual(
            conn.execute("SELECT llm_call_count FROM prompts").fetchone()[0], 1
        )
        self.assertEqual(
            conn.execute("SELECT discarding_line FROM file_offsets").fetchone()[0], 0
        )

    def test_oversized_record_is_skipped_across_syncs(self):
        conn = memory_db()
        self.addCleanup(conn.close)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "copilot.jsonl"
            self._write_source(
                path, b"x" * (db.MAX_JSONL_LINE_BYTES + 100)
            )
            with mock.patch("promptsuite_telemetry.db.log_error") as log_error:
                imported = copilot.import_file(
                    conn, str(path), max_bytes=db.MAX_JSONL_LINE_BYTES
                )
                self.assertEqual(imported, 0)
                self.assertEqual(
                    conn.execute(
                        "SELECT byte_offset, discarding_line FROM file_offsets"
                    ).fetchone(),
                    (db.MAX_JSONL_LINE_BYTES, 1),
                )
                imported = copilot.import_file(
                    conn, str(path), max_bytes=db.MAX_JSONL_LINE_BYTES
                )
            self.assertEqual(imported, 1)
            self._assert_following_event_imported(conn)
            log_error.assert_called_once()

    def test_smaller_read_limit_skips_record_and_imports_next_sync(self):
        conn = memory_db()
        self.addCleanup(conn.close)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "copilot.jsonl"
            self._write_source(path, b"x" * 4096)
            with mock.patch("promptsuite_telemetry.db.log_error"):
                for expected_offset in (1024, 2048, 3072, 4096):
                    self.assertEqual(
                        copilot.import_file(conn, str(path), max_bytes=1024), 0
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT byte_offset, discarding_line FROM file_offsets"
                        ).fetchone(),
                        (expected_offset, 1),
                    )
                imported = copilot.import_file(conn, str(path), max_bytes=1024)
            self.assertEqual(imported, 1)
            self._assert_following_event_imported(conn)

    def test_expired_budget_skips_record_and_imports_next_sync(self):
        conn = memory_db()
        self.addCleanup(conn.close)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "copilot.jsonl"
            self._write_source(
                path, b"x" * (db.READ_CHUNK_BYTES * 3)
            )
            clock = iter(
                (0.0, 0.0, 2.0, 2.0) * 3 + (0.0, 0.0, 2.0, 2.0, 2.0)
            )
            with mock.patch(
                "promptsuite_telemetry.db.time.monotonic", side_effect=lambda: next(clock)
            ), mock.patch("promptsuite_telemetry.db.log_error"):
                for expected_offset in (
                    db.READ_CHUNK_BYTES,
                    db.READ_CHUNK_BYTES * 2,
                    db.READ_CHUNK_BYTES * 3,
                ):
                    self.assertEqual(
                        copilot.import_file(
                            conn,
                            str(path),
                            max_bytes=db.MAX_JSONL_LINE_BYTES,
                            budget_s=1.0,
                        ),
                        0,
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT byte_offset, discarding_line FROM file_offsets"
                        ).fetchone(),
                        (expected_offset, 1),
                    )
                imported = copilot.import_file(
                    conn,
                    str(path),
                    max_bytes=db.MAX_JSONL_LINE_BYTES,
                    budget_s=1.0,
                )
            self.assertEqual(imported, 1)
            self._assert_following_event_imported(conn)

    def test_v3_file_offsets_gain_discard_state_on_upgrade(self):
        conn = memory_db()
        self.addCleanup(conn.close)
        conn.execute("ALTER TABLE file_offsets DROP COLUMN discarding_line")
        conn.execute("PRAGMA user_version=3")
        db.init_db(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(file_offsets)")}
        self.assertIn("discarding_line", columns)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)


class PromptTotalsTests(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        add_prompt(self.conn, "p1")

    def tearDown(self):
        self.conn.close()

    def call(self, key, model, aiu=None):
        db.upsert_call(self.conn, {"call_key": key, "prompt_id": "p1", "client": "claude-code", "model": model,
                                   "ts": db.now_iso(), "input_tokens": 1_000_000,
                                   "nano_aiu": None if aiu is None else int(aiu * 1e9)})
        db.recompute_prompt(self.conn, "p1")

    def row(self):
        return self.conn.execute("SELECT input_tokens, llm_call_count, ai_units FROM prompts "
                                 "WHERE prompt_id='p1'").fetchone()

    def test_any_model_counts_tokens_no_price_needed(self):
        self.call("a", "claude-opus-5")
        self.call("b", "mystery-model")
        self.assertEqual(self.row(), (2_000_000, 2, None))

    def test_ai_units_only_when_reported(self):
        self.call("a", "gpt-x", aiu=1.5)
        self.assertEqual(self.row(), (1_000_000, 1, 1.5))

    def test_no_calls(self):
        db.recompute_prompt(self.conn, "p1")
        self.assertEqual(self.row(), (0, 0, None))
        db.recompute_prompt(self.conn, "missing")  # unknown prompt: nothing happens

    def test_old_database_is_recomputed_on_upgrade(self):
        self.call("a", "claude-opus-5")
        self.conn.execute("UPDATE prompts SET input_tokens=0")
        self.conn.execute("PRAGMA user_version=2")
        db.init_db(self.conn)
        self.assertEqual(self.row()[0], 1_000_000)


class McpConsistencyTests(unittest.TestCase):
    def test_pending_hook_rows_are_excluded(self):
        conn = memory_db()
        try:
            add_prompt(conn, "p1")
            add_prompt(conn, "cph:s1:1")
            with mock.patch("promptsuite_telemetry.mcp_server._sync"):
                self.assertEqual([r["prompt_id"] for r in call_tool(conn, "turn_summary")], ["p1"])
                days = call_tool(conn, "daily_usage", {"days": 1})
            self.assertEqual(days[0]["prompts"], 1)
            self.assertIn("output_tokens", days[0])
            self.assertNotIn("cost_usd", days[0])
        finally:
            conn.close()


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.conn = memory_db()
        self.addCleanup(self.conn.close)
        self.path = str(Path(self._tmp.name) / "x.jsonl")
        Path(self.path).write_text("x" * 100)
        patcher = mock.patch.object(copilot, "RETENTION_BYTES", 10)
        patcher.start()
        self.addCleanup(patcher.stop)
        with db.tx(self.conn):
            db._set_offset(self.conn, self.path, "copilot_otel", 100, os.stat(self.path))

    def test_recently_written_file_is_not_truncated(self):
        copilot._truncate_if_large(self.conn, self.path)
        self.assertEqual(os.stat(self.path).st_size, 100)

    def test_quiet_fully_imported_file_is_truncated_and_offset_reset(self):
        copilot._truncate_if_large(self.conn, self.path, quiet_s=0)
        self.assertEqual(os.stat(self.path).st_size, 0)
        self.assertEqual(self.conn.execute("SELECT byte_offset FROM file_offsets").fetchone()[0], 0)

    def test_unimported_bytes_block_truncation(self):
        with open(self.path, "a") as f:
            f.write("more")
        copilot._truncate_if_large(self.conn, self.path, quiet_s=0)
        self.assertEqual(os.stat(self.path).st_size, 104)


if __name__ == "__main__":
    unittest.main()
