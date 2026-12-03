"""Regression tests for the 2026-12-03 review fixes."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prompt_telemetry import __version__, claude, cli, copilot, db, mcp_server, report


class HomeTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {"PROMPT_TELEMETRY_HOME": str(self.tmp / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)


def assistant(mid, ts, tools=(), out=5):
    return json.dumps({
        "type": "assistant", "sessionId": "s1", "timestamp": ts, "requestId": "r",
        "message": {"id": mid, "model": "claude-sonnet-5-5",
                    "content": [{"type": "tool_use", "id": t} for t in tools],
                    "usage": {"input_tokens": 10, "output_tokens": out}}})


class TailTests(HomeTestCase):
    def test_tail_hides_copilot_hook_placeholders(self):
        copilot.handle_hook({"sessionId": "cs", "prompt": "secret-ish placeholder", "timestamp": 1_700_000_000_000})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            report.tail(self.conn, 5)
        self.assertNotIn("placeholder", buf.getvalue())

    def test_tail_rejects_non_positive_n(self):
        for n in ("0", "-1"):
            with self.subTest(n=n), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                cli.main(["tail", "-n", n])


class ClaudeStopRaceTests(HomeTestCase):
    def test_async_stop_after_next_prompt_closes_the_right_prompt(self):
        tp = self.tmp / "t.jsonl"
        tp.write_text("")
        base = {"session_id": "s1", "transcript_path": str(tp), "cwd": str(self.tmp)}
        claude.handle_hook({**base, "hook_event_name": "UserPromptSubmit", "prompt": "a"})
        (a,) = self.conn.execute("SELECT prompt_id FROM prompts").fetchone()
        a_start = self.conn.execute("SELECT started_at FROM prompts").fetchone()[0]
        reply_ts = db.add_seconds(a_start, 0.001)
        stop_received = db.add_seconds(a_start, 0.002)
        tp.write_text(assistant("m1", reply_ts) + "\n")
        # The next prompt is recorded before the async Stop for prompt A gets to run.
        with mock.patch.object(db, "now_iso", return_value=db.add_seconds(a_start, 1)):
            claude.handle_hook({**base, "hook_event_name": "UserPromptSubmit", "prompt": "b"})
        self.assertEqual(self.conn.execute("SELECT status FROM prompts WHERE prompt_id=?", (a,)).fetchone()[0],
                         "aborted")
        with mock.patch.object(db, "now_iso", return_value=stop_received):
            claude.handle_hook({**base, "hook_event_name": "Stop"})
        rows = dict(self.conn.execute("SELECT prompt_id, status FROM prompts").fetchall())
        self.assertEqual(rows.pop(a), "done")
        self.assertEqual(list(rows.values()), ["open"])  # prompt B is still running

    def test_tool_uses_counted_across_batches(self):
        tp = self.tmp / "t.jsonl"
        tp.write_text("")
        base = {"session_id": "s1", "transcript_path": str(tp), "cwd": str(self.tmp)}
        claude.handle_hook({**base, "hook_event_name": "UserPromptSubmit", "prompt": "a"})
        ts = db.now_iso()
        with open(tp, "a") as f:
            f.write(assistant("m1", ts, ["t1"]) + "\n")
        claude.ingest_transcript(self.conn, str(tp))
        with open(tp, "a") as f:
            f.write(assistant("m1", ts, ["t2"]) + "\n")
        claude.ingest_transcript(self.conn, str(tp))
        claude.ingest_transcript(self.conn, str(tp))  # no new lines: count must not change
        self.assertEqual(self.conn.execute("SELECT tool_uses FROM llm_calls").fetchone()[0], 2)


class CopilotOpenTraceTests(HomeTestCase):
    def test_root_still_sets_final_status_after_incomplete(self):
        old = 1_000_000_000_000_000_000  # 2001
        with db.tx(self.conn):
            copilot._ensure_trace(self.conn, "t" * 32, copilot.CLI, None, db.ns_to_iso(old))
            copilot.join_pending(self.conn)
        st = lambda: self.conn.execute("SELECT status FROM prompts").fetchone()[0]  # noqa: E731
        self.assertEqual(st(), "incomplete")
        root = {"traceId": "t" * 32, "spanId": "root", "name": "invoke_agent x",
                "startTimeUnixNano": str(old), "endTimeUnixNano": str(old + 10**9), "attributes": []}
        with db.tx(self.conn):
            copilot._handle_batch(self.conn, [json.dumps(root)], copilot.CLI, {"unknown": 0, "bad": 0})
        self.assertEqual(st(), "done")


class McpTests(HomeTestCase):
    def test_daily_spend_includes_ai_units(self):
        with mock.patch.object(mcp_server, "_sync"):
            self.conn.execute("INSERT INTO sessions (session_id, client, started_at) VALUES ('s','copilot-cli',?)",
                              (db.now_iso(),))
            self.conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, cost_basis, ai_units) "
                              "VALUES ('cp:x','s','copilot-cli',?,'copilot_aiu',2.5)", (db.now_iso(),))
            rows = mcp_server.call_tool(self.conn, "daily_spend", {"days": 1})
        self.assertEqual(rows[0]["ai_units"], 2.5)

    def test_server_version_matches_package(self):
        r = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, self.conn)
        self.assertEqual(r["result"]["serverInfo"]["version"], __version__)


if __name__ == "__main__":
    unittest.main()
