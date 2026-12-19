"""Phase 4 and 5 hardening: bounded MCP stdin lines (F-04) and preview opt-out (F-06)."""

from __future__ import annotations

import io
import json
import os
import sqlite3
import unittest
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)

from promptsuite_telemetry import db, mcp_server
from promptsuite_telemetry.mcp_server import call_tool, serve


class McpLineLimitTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        db.init_db(self.conn)

    def tearDown(self):
        self.conn.close()

    def _serve(self, text: str) -> list[dict]:
        out = io.StringIO()
        with mock.patch.object(db, "connect", return_value=self.conn):
            serve(io.StringIO(text), out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_oversized_line_gets_error_and_next_request_succeeds(self):
        big = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"pad": "x" * 200}})
        ping = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        with mock.patch.object(mcp_server, "MAX_LINE_BYTES", 64):
            messages = self._serve(big + "\n" + ping + "\n")
        self.assertEqual(messages[0]["error"]["code"], -32600)
        self.assertEqual(messages[0]["error"]["message"], "request line too large")
        self.assertEqual(messages[1]["id"], 2)
        self.assertIn("result", messages[1])

    def test_oversized_final_line_without_newline_is_reported_once(self):
        big = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"pad": "x" * 300}})
        with mock.patch.object(mcp_server, "MAX_LINE_BYTES", 64):
            messages = self._serve(big)
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["error"]["code"], -32600)

    def test_blank_lines_are_ignored(self):
        messages = self._serve("\n   \n" + json.dumps({"jsonrpc": "2.0", "id": 3, "method": "ping"}) + "\n")
        self.assertEqual([m["id"] for m in messages], [3])


class PreviewOptOutTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        db.init_db(self.conn)
        db.upsert_session(self.conn, "s1", "claude-code")
        self.conn.execute(
            "INSERT INTO prompts (prompt_id, session_id, client, started_at) VALUES ('p1','s1','claude-code',?)",
            (db.now_iso(),),
        )

    def tearDown(self):
        self.conn.close()

    def test_preview_is_refused_when_opted_out(self):
        with mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_MCP_NO_PREVIEWS": "1"}):
            with self.assertRaises(ValueError):
                call_tool(self.conn, "turn_summary", {"include_preview": True})
            self.assertEqual(call_tool(self.conn, "turn_summary", {"include_preview": False})[0]["prompt_id"], "p1")

    def test_preview_allowed_when_env_unset_or_false(self):
        var = "PROMPTSUITE_TELEMETRY_MCP_NO_PREVIEWS"
        for value in (None, "0", "no", ""):
            with self.subTest(value=value), mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(var, None)
                if value is not None:
                    os.environ[var] = value
                self.assertEqual(call_tool(self.conn, "turn_summary", {"include_preview": True})[0]["prompt_id"], "p1")

    def test_opt_out_accepts_truthy_words(self):
        for value in ("true", "YES", " on "):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_MCP_NO_PREVIEWS": value}):
                self.assertTrue(mcp_server._previews_disabled())


if __name__ == "__main__":
    unittest.main()
