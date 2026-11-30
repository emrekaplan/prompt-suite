import io
import json
import sqlite3
import unittest

from prompt_telemetry import db
from prompt_telemetry.mcp_server import call_tool, serve


class McpServerTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        db.init_db(self.conn)
        db.upsert_session(self.conn, "s1", "claude-code")
        self.conn.execute(
            """INSERT INTO prompts
               (prompt_id, session_id, client, started_at, cost_basis)
               VALUES ('p1','s1','claude-code',?,'api')""",
            (db.now_iso(),),
        )

    def tearDown(self):
        self.conn.close()

    def test_queries_and_feedback(self):
        self.assertEqual(call_tool(self.conn, "turn_summary", {"limit": 999})[0]["prompt_id"], "p1")
        result = call_tool(self.conn, "record_feedback", {"prompt_id": "p1", "score": 5})
        self.assertEqual(result["score"], 5)
        self.assertEqual(self.conn.execute("SELECT feedback_score FROM prompts").fetchone()[0], 5)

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
        self.assertEqual(messages[0]["result"]["serverInfo"]["name"], "prompt_telemetry")
        self.assertTrue(any(t["name"] == "record_feedback" for t in messages[1]["result"]["tools"]))


if __name__ == "__main__":
    unittest.main()
