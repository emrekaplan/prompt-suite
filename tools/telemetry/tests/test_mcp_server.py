import io
import json
import sqlite3
import unittest
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)

from promptsuite_telemetry import db, mcp_server
from promptsuite_telemetry.mcp_server import call_tool, serve


class McpServerTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        db.init_db(self.conn)
        db.upsert_session(self.conn, "s1", "claude-code")
        self.conn.execute(
            """INSERT INTO prompts
               (prompt_id, session_id, client, started_at)
               VALUES ('p1','s1','claude-code',?)""",
            (db.now_iso(),),
        )

    def tearDown(self):
        self.conn.close()

    def test_queries_and_feedback(self):
        self.assertEqual(call_tool(self.conn, "turn_summary", {"limit": 1})[0]["prompt_id"], "p1")
        result = call_tool(self.conn, "record_feedback", {"prompt_id": "p1", "score": 5})
        self.assertEqual(result["score"], 5)
        self.assertEqual(self.conn.execute("SELECT feedback_score FROM prompts").fetchone()[0], 5)

    def test_tool_arguments_are_strictly_validated(self):
        invalid = (
            ("turn_summary", {"limit": 999}),
            ("turn_summary", {"include_preview": "false"}),
            ("daily_usage", {"days": 1.5}),
            ("waste_report", {"days": 0}),
            ("record_feedback", {"prompt_id": "p1", "score": 3.9}),
            ("record_feedback", {"prompt_id": "p1", "score": True}),
            ("record_feedback", {"prompt_id": "p1", "score": 5, "note": "x" * 1001}),
            ("anomaly_alerts", {"factor": float("nan")}),
            ("anomaly_alerts", {"factor": float("inf")}),
            ("anomaly_alerts", {"factor": 10**400}),
        )
        for name, arguments in invalid:
            with self.subTest(name=name, arguments=arguments), self.assertRaises(ValueError):
                call_tool(self.conn, name, arguments)

    def test_sync_passes_read_limits(self):
        with mock.patch.object(mcp_server, "_last_sync", 0), \
                mock.patch.object(mcp_server.time, "monotonic", return_value=10), \
                mock.patch("promptsuite_telemetry.copilot.import_all") as import_all:
            mcp_server._sync(self.conn)
        import_all.assert_called_once_with(
            self.conn,
            retention=False,
            max_bytes=mcp_server.SYNC_MAX_BYTES,
            budget_s=mcp_server.SYNC_BUDGET_S,
        )

    def test_stdio_protocol(self):
        requests = "\n".join((
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        )) + "\n"
        old_connect = db.connect
        db.connect = lambda: self.conn
        try:
            output = io.StringIO()
            serve(io.StringIO(requests), output)
        finally:
            db.connect = old_connect
        messages = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(messages[0]["result"]["serverInfo"]["name"], "promptsuite-telemetry")
        self.assertTrue(any(t["name"] == "record_feedback" for t in messages[1]["result"]["tools"]))

    def _run(self, *messages):
        out = io.StringIO()
        old_connect = db.connect
        db.connect = lambda: self.conn
        try:
            serve(io.StringIO("\n".join(m if isinstance(m, str) else json.dumps(m) for m in messages) + "\n"), out)
        finally:
            db.connect = old_connect
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_malformed_and_notification_input(self):
        replies = self._run(
            [], "[1,2]", "not json",
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}},
            {"jsonrpc": "2.0", "id": 7, "method": "ping"},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": "x"},
        )
        self.assertEqual([r["error"]["code"] for r in replies[:3]], [-32600, -32600, -32700])
        self.assertEqual(replies[3], {"jsonrpc": "2.0", "id": 7, "result": {}})  # notification got no reply
        self.assertEqual(replies[4]["error"]["code"], -32602)

    def test_tool_errors(self):
        replies = self._run(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "record_feedback", "arguments": {"prompt_id": "p1", "score": 9}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "record_feedback", "arguments": {"prompt_id": "p1", "score": 3.9}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "nope"}},
        )
        self.assertTrue(replies[0]["result"]["isError"])
        self.assertTrue(replies[1]["result"]["isError"])
        self.assertEqual(replies[2]["error"]["code"], -32602)


if __name__ == "__main__":
    unittest.main()


class TransactionRobustnessTests(unittest.TestCase):
    """Regression: `mcp import: OperationalError('cannot start a transaction within a transaction')`."""

    def setUp(self):
        self.conn = sqlite3.connect(":memory:", isolation_level=None)
        db.init_db(self.conn)
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("CREATE TABLE par(id INTEGER PRIMARY KEY)")
        self.conn.execute("CREATE TABLE chi(p INTEGER REFERENCES par(id) DEFERRABLE INITIALLY DEFERRED)")

    def tearDown(self):
        self.conn.close()

    def test_failed_commit_does_not_poison_the_connection(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with db.tx(self.conn):
                self.conn.execute("INSERT INTO chi VALUES (99)")  # fails at COMMIT
        self.assertFalse(self.conn.in_transaction)
        with db.tx(self.conn):  # used to raise "cannot start a transaction within a transaction"
            self.conn.execute("INSERT INTO par VALUES (1)")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM par").fetchone()[0], 1)

    def test_tx_joins_an_open_transaction(self):
        self.conn.execute("BEGIN IMMEDIATE")
        with db.tx(self.conn):
            self.conn.execute("INSERT INTO par VALUES (1)")
        with self.assertRaises(RuntimeError), db.tx(self.conn):
            self.conn.execute("INSERT INTO par VALUES (2)")
            raise RuntimeError("boom")
        self.conn.execute("COMMIT")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT id FROM par")], [1])

    def test_mcp_import_recovers_after_an_open_transaction(self):
        self.conn.execute("BEGIN IMMEDIATE")  # stale state left by an earlier failure
        with mock.patch.object(mcp_server, "_last_sync", 0), \
                mock.patch("promptsuite_telemetry.copilot.default_files", return_value=[]), \
                mock.patch.object(db, "log_error") as log_error:
            mcp_server._sync(self.conn)
        log_error.assert_not_called()
        db._rollback(self.conn)
        self.assertFalse(self.conn.in_transaction)
