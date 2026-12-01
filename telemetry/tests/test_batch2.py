import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prompt_telemetry import copilot, db, prices
from prompt_telemetry.mcp_server import call_tool


def memory_db():
    conn = sqlite3.connect(":memory:", isolation_level=None)
    db.init_db(conn)
    db.upsert_session(conn, "s1", "claude-code")
    return conn


def add_prompt(conn, pid, started=None):
    conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, cost_basis) "
                 "VALUES (?, 's1', 'claude-code', ?, 'api_list')", (pid, started or db.now_iso()))


class PartialCostTests(unittest.TestCase):
    def setUp(self):
        self.conn = memory_db()
        add_prompt(self.conn, "p1")

    def tearDown(self):
        self.conn.close()

    def call(self, key, model):
        db.upsert_call(self.conn, {"call_key": key, "prompt_id": "p1", "client": "claude-code",
                                   "model": model, "ts": db.now_iso(), "input_tokens": 1_000_000})
        db.recompute_prompt(self.conn, "p1")

    def row(self):
        return self.conn.execute("SELECT cost_usd, cost_incomplete FROM prompts WHERE prompt_id='p1'").fetchone()

    def test_known_cost_is_kept_when_another_call_is_unpriced(self):
        self.call("a", "claude-opus-5")
        self.assertEqual(self.row(), (5.0, 0))
        self.call("b", "mystery-model")
        self.assertEqual(self.row(), (5.0, 1))

    def test_all_unpriced_is_null(self):
        self.call("a", "mystery-model")
        self.assertEqual(self.row(), (None, 1))

    def test_no_calls_is_complete_and_null(self):
        db.recompute_prompt(self.conn, "p1")
        self.assertEqual(self.row(), (None, 0))

    def test_v2_database_is_recomputed_on_upgrade(self):
        self.call("a", "claude-opus-5")
        self.call("b", "mystery-model")
        self.conn.execute("UPDATE prompts SET cost_usd=NULL, cost_incomplete=0")  # what v2 stored
        self.conn.execute("PRAGMA user_version=2")
        db.init_db(self.conn)
        self.assertEqual(self.row(), (5.0, 1))


class PriceCacheTests(unittest.TestCase):
    def test_recycled_connection_id_does_not_serve_stale_rows(self):
        a, b = memory_db(), sqlite3.connect(":memory:")
        try:
            self.assertIsNotNone(prices.lookup(a, "claude-opus-5", None))
            b.executescript("CREATE TABLE prices (price_id, model_prefix, effective_from, min_prompt_tokens, "
                            "in_per_m, out_per_m, cache_write_5m_per_m, cache_write_1h_per_m, cache_read_per_m)")
            prices._cache[id(b)] = prices._cache[id(a)]  # simulate id(b) == id of a collected connection
            self.assertIsNone(prices.lookup(b, "claude-opus-5", None))
        finally:
            a.close()
            b.close()


class McpConsistencyTests(unittest.TestCase):
    def test_pending_hook_rows_are_excluded_and_unpriced_flag_exposed(self):
        conn = memory_db()
        try:
            add_prompt(conn, "p1")
            add_prompt(conn, "cph:s1:1")
            with mock.patch("prompt_telemetry.mcp_server._sync"):
                self.assertEqual([r["prompt_id"] for r in call_tool(conn, "turn_summary")], ["p1"])
                days = call_tool(conn, "daily_spend", {"days": 1})
            self.assertEqual(days[0]["prompts"], 1)
            self.assertIn("prompts_with_unpriced_calls", days[0])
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
