import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import recording_on  # noqa: F401

from prompt_telemetry import (
    claude,
    copilot,
    dashboard,
    db,
    hook,
    install,
    manage,
    mcp_server,
    report,
    summary,
)


class CoverageEdgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        env = mock.patch.dict(os.environ, {
            "PROMPT_TELEMETRY_HOME": str(self.home),
            "COPILOT_OTEL_FILE_EXPORTER_PATH": "",
        })
        env.start()
        self.addCleanup(env.stop)
        self.conn = sqlite3.connect(":memory:", isolation_level=None)
        db.init_db(self.conn)
        self.addCleanup(self.conn.close)

    def prompt(self, prompt_id="p1", session_id="s1", started=None, **extra):
        db.upsert_session(self.conn, session_id, extra.get("client", "claude-code"), started,
                          repo=extra.get("repo", "repo"), branch=extra.get("branch", "main"))
        columns = ["prompt_id", "session_id", "client", "started_at", "status"]
        values = [prompt_id, session_id, extra.get("client", "claude-code"),
                  started or db.now_iso(), extra.get("status", "done")]
        for name in ("model", "prompt_preview", "route_strategy", "route_tier", "route_effort",
                     "route_escalated", "feedback_score", "feedback_note", "error_type"):
            if name in extra:
                columns.append(name)
                values.append(extra[name])
        self.conn.execute(
            f"INSERT INTO prompts ({', '.join(columns)}) VALUES ({', '.join('?' * len(values))})",
            values,
        )

    def test_assistant_call_rejects_partial_and_handles_content_variants(self):
        invalid = [
            None,
            {"type": "user", "message": {}},
            {"type": "assistant", "message": []},
            {"type": "assistant", "message": {"usage": []}},
            {"type": "assistant", "message": {"usage": {}, "model": "<synthetic>"}},
            {"type": "assistant", "message": {"usage": {}, "model": "m"}},
        ]
        self.assertEqual([claude.assistant_call(e or {}) for e in invalid],
                         [None, None, None, None, None, None])

        entry = {
            "type": "assistant",
            "uuid": "fallback-id",
            "timestamp": "2026-01-01T00:00:00Z",
            "message": {
                "model": "m",
                "usage": {"cache_creation": {"ephemeral_1h_input_tokens": 9}},
                "content": [
                    None,
                    {"type": "tool_use", "name": 5},
                    {"type": "tool_use", "name": "X" * 250},
                    {"type": "text", "text": "route"},
                    "ignored",
                ],
            },
        }
        call = claude.assistant_call(entry)
        self.assertEqual(call["key"], "fallback-id")
        self.assertEqual(call["cache_write_tokens"], 9)
        self.assertIsNone(call["tools"][0][1])
        self.assertEqual(len(call["tools"][1][1]), 200)
        self.assertEqual(call["texts"], ["route"])

    def test_parse_batch_skips_bad_records_and_records_tool_errors(self):
        self.prompt()
        lines = [
            "",
            "{",
            "[]",
            json.dumps({"message": []}),
            json.dumps({"type": "user", "sessionId": "s1", "message": []}),
            json.dumps({
                "type": "user", "sessionId": "s1", "timestamp": db.now_iso(),
                "message": {"content": [
                    None,
                    {"type": "text"},
                    {"type": "tool_result", "tool_use_id": "t1", "is_error": True},
                ]},
            }),
            json.dumps({
                "type": "assistant", "sessionId": "s1", "timestamp": db.now_iso(),
                "message": {
                    "id": "m1", "model": "m",
                    "usage": {"input_tokens": 2},
                    "content": [
                        {"type": "tool_use", "id": "t1", "name": "Bash"},
                        {"type": "text", "text": "plain text"},
                    ],
                },
            }),
            json.dumps({
                "type": "assistant", "sessionId": "s1", "timestamp": db.now_iso(),
                "message": {"id": "m2", "model": "m", "usage": {"input_tokens": 1}},
            }),
        ]
        with mock.patch.object(db, "log_error") as logged:
            touched = claude._parse_batch(self.conn, lines, "p1", "s1", False)
        self.assertEqual(touched, {"p1"})
        self.assertTrue(logged.called)
        self.assertEqual(
            self.conn.execute("SELECT status FROM tool_calls WHERE call_key='t1'").fetchone(),
            ("error",),
        )

    def test_claude_finalize_and_hook_guard_edges(self):
        claude.handle_hook([])
        claude.handle_hook({"sessionId": "copilot"})
        claude.handle_hook({"session_id": "missing-path"})
        claude.handle_hook({"session_id": "s", "transcript_path": "x", "hook_event_name": "Other"})
        self.prompt("p-close", started="2026-01-01T00:00:00.000Z", status="aborted")
        claude.finalize(self.conn, "p-close", close=True, completed=False)
        self.assertEqual(
            self.conn.execute("SELECT status FROM prompts WHERE prompt_id='p-close'").fetchone(),
            ("aborted",),
        )
        self.prompt("p-open", started="2026-01-01T00:00:00.000Z", status="open")
        claude.finalize(self.conn, "p-open", close=False)
        self.assertEqual(
            self.conn.execute("SELECT ended_at, status FROM prompts WHERE prompt_id='p-open'").fetchone(),
            (None, "open"),
        )

        with mock.patch.object(claude, "db") as fake_db:
            fake_db.connect.side_effect = RuntimeError("database unavailable")
            with self.assertRaises(RuntimeError):
                claude.handle_hook({
                    "session_id": "s", "transcript_path": "x",
                    "hook_event_name": "UserPromptSubmit",
                })

    def test_copilot_attribute_and_otlp_shape_variants(self):
        self.assertIsNone(copilot._anyvalue({"bytesValue": "x"}))
        self.assertEqual(copilot._anyvalue({"boolValue": False}), False)
        self.assertEqual(copilot._attrs([None, {"key": "k", "value": 4}]), {"k": 4})
        self.assertEqual(copilot._attrs("bad"), {})

        cases = [
            {"resourceSpans": "bad"},
            {"resourceSpans": [None]},
            {"resourceSpans": [{"scopeSpans": "bad"}]},
            {"resourceSpans": [{"scopeSpans": [None]}]},
            {"resourceSpans": [{"scopeSpans": [{"spans": "bad"}]}]},
        ]
        counters = {"unknown": 0}
        for value in cases:
            self.assertEqual(list(copilot.iter_spans(value, counters)), [])
        self.assertEqual(counters["unknown"], len(cases))

    def test_copilot_batch_ignores_non_recording_and_nested_agent_spans(self):
        counters = {"bad": 0, "unknown": 0}
        spans = [
            {
                "traceId": "ignored-trace", "spanId": "ignored-span", "name": "other",
                "attributes": {"gen_ai.operation.name": "unknown"},
            },
            {
                "traceId": "nested-trace", "spanId": "nested-span", "parentSpanId": "parent",
                "name": "invoke_agent nested",
                "attributes": {"gen_ai.operation.name": "invoke_agent"},
            },
        ]
        with mock.patch("prompt_telemetry.settings.recording_at", return_value=False):
            copilot._handle_batch(self.conn, [json.dumps(s) for s in spans], copilot.CLI, counters)
        self.assertEqual(counters, {"bad": 0, "unknown": 0})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM prompts").fetchone()[0], 0)

    def test_copilot_import_budget_error_and_retention_paths(self):
        with mock.patch.object(copilot, "default_files", return_value=["one", "two"]), \
                mock.patch.object(copilot, "import_file", side_effect=[3, OSError("bad")]) as importing, \
                mock.patch.object(copilot, "_truncate_if_large") as truncate, \
                mock.patch.object(db, "log_error") as logged, \
                mock.patch.object(copilot.time, "monotonic", side_effect=[0, 0.1, 0.2, 0.3, 0.4]):
            self.assertEqual(copilot.import_all(self.conn, budget_s=1, retention=True), 3)
        self.assertEqual(importing.call_count, 2)
        truncate.assert_called_once_with(self.conn, "one")
        self.assertTrue(logged.called)

        clock = mock.Mock(side_effect=[0, 2])
        with mock.patch.object(copilot, "default_files", return_value=["one"]), \
                mock.patch.object(copilot.time, "monotonic", clock):
            self.assertEqual(copilot.import_all(self.conn, budget_s=1), 0)

    def test_copilot_truncate_rechecks_file_before_writing(self):
        path = self.home / "large.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * (copilot.RETENTION_BYTES + 1))
        st = path.stat()
        self.conn.execute(
            "INSERT INTO file_offsets(path,kind,byte_offset,inode,size,discarding_line,updated_at) "
            "VALUES(?,? ,?,?,?,?,?)",
            (str(path), "copilot_otel", st.st_size, st.st_ino, st.st_size, 0, db.now_iso()),
        )
        with mock.patch.object(copilot.time, "time", return_value=st.st_mtime + 1000):
            copilot._truncate_if_large(self.conn, str(path), quiet_s=1)
        self.assertEqual(path.stat().st_size, 0)

    def test_db_timestamp_and_bounded_ingest_edges(self):
        self.assertEqual(db.to_ns("1970-01-01T00:00:00"), 0)
        self.assertEqual(db.to_ns(1.5), 1_500_000_000)
        self.assertEqual(db.to_ns(1.5e14), 150_000_000_000_000_000)
        self.assertIsNone(db.to_ns(object()))

        path = self.home / "oversized.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * 100 + b"unfinished")
        with mock.patch.object(db, "MAX_JSONL_LINE_BYTES", 2), \
                mock.patch.object(db, "log_error") as logged:
            self.assertEqual(db.ingest_file(
                self.conn, str(path), "kind", lambda lines: self.fail("no complete lines"),
                max_bytes=5,
            ), 0)
        logged.assert_called_once()

        path.write_bytes(b"new\n")
        handled = []
        self.assertEqual(db.ingest_file(self.conn, str(path), "kind", handled.extend), 1)
        self.assertEqual(handled, ["new"])

    def test_install_json_and_atomic_write_errors_are_safe(self):
        path = self.home / "settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.assertIsNone(install._read_json(str(path)))
        path.write_text(" \n")
        self.assertIsNone(install._read_json(str(path)))
        path.write_text("[]")
        with self.assertRaisesRegex(install.ApplyError, "JSON object"):
            install._read_json(str(path))
        path.write_text("{")
        with self.assertRaisesRegex(install.ApplyError, "not valid JSON"):
            install._read_json(str(path))
        with mock.patch("builtins.open", side_effect=PermissionError("denied")):
            with self.assertRaisesRegex(install.ApplyError, "cannot read"):
                install._read_json(str(path))

        self.assertFalse(install._is_ours(None, "claude"))
        self.assertTrue(install._is_ours({"bash": "prompt_telemetry hook claude"}, "claude"))
        with mock.patch.object(install.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                install._write_json(str(path), {})
        self.assertFalse(any(p.name.startswith(".prompt_telemetry-") for p in self.home.iterdir()))

    def test_mcp_tools_and_protocol_error_branches(self):
        self.prompt(client="claude-code")
        self.conn.execute(
            "INSERT INTO tool_calls(call_key,prompt_id,status,name) VALUES('t1','p1','ok','Bash')"
        )
        self.assertEqual(mcp_server.call_tool(self.conn, "tool_stats"), [
            {"client": "claude-code", "tool_calls": 1, "prompts": 1},
        ])
        with self.assertRaisesRegex(ValueError, "arguments must be an object"):
            mcp_server.call_tool(self.conn, "turn_summary", [])
        with self.assertRaisesRegex(ValueError, "note must be a string"):
            mcp_server.call_tool(self.conn, "record_feedback", {
                "prompt_id": "p1", "score": 5, "note": 5,
            })
        with self.assertRaisesRegex(ValueError, "was not found"):
            mcp_server.call_tool(self.conn, "record_feedback", {
                "prompt_id": "missing", "score": 5,
            })

        self.assertEqual(mcp_server.handle([], self.conn)["error"]["code"], -32600)
        self.assertEqual(mcp_server.handle({"id": 1, "method": 4}, self.conn)["error"]["code"], -32600)
        self.assertEqual(mcp_server.handle(
            {"id": 1, "method": "tools/call", "params": {"name": "x", "arguments": []}},
            self.conn,
        )["error"]["code"], -32602)
        self.assertEqual(
            mcp_server.handle({"id": 9, "method": "not-a-method"}, self.conn)["error"]["code"],
            -32601,
        )

    def test_manage_and_summary_optional_window_branches(self):
        self.prompt()
        with self.assertRaisesRegex(ValueError, "score must"):
            manage.set_feedback(self.conn, "p1", 0)
        with self.assertRaisesRegex(ValueError, "at most 1000"):
            manage.set_feedback(self.conn, "p1", 5, "x" * 1001)
        manage.set_feedback(self.conn, "p1", None, "ignored")
        self.assertEqual(
            self.conn.execute("SELECT feedback_note FROM prompts").fetchone(),
            (None,),
        )
        columns, rows = manage.export_rows(
            self.conn, since=date.fromisoformat(db.now_iso()[:10]), until=None,
        )
        self.assertIn("prompt_id", columns)
        self.assertEqual(len(rows), 1)

        with mock.patch("prompt_telemetry.settings.store", return_value="sqlite"), \
                mock.patch.object(db, "connect", return_value=self.conn):
            self.assertEqual(len(summary.load_prompts(None, None)), 1)

    def test_mcp_server_survives_blank_malformed_and_internal_errors(self):
        output = io.StringIO()
        stream = io.StringIO("\nnot-json\n" + json.dumps({"id": 1, "method": "ping"}) + "\n")
        with mock.patch.object(db, "connect", return_value=self.conn), \
                mock.patch.object(mcp_server, "handle", side_effect=RuntimeError("boom")), \
                mock.patch.object(db, "log_error") as logged:
            mcp_server.serve(stream, output)
        replies = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(replies[0]["error"]["code"], -32700)
        self.assertEqual(replies[1]["error"]["code"], -32603)
        logged.assert_called_once_with("mcp: RuntimeError('boom')")

    def test_reporting_and_dashboard_optional_fields(self):
        self.prompt(
            started="2026-01-01T00:00:00.000Z", status="done", model="m", prompt_preview="hello",
            route_strategy="balanced", route_tier="eco", route_effort="medium",
            route_escalated=1, feedback_score=4, feedback_note=None,
        )
        self.conn.execute(
            "INSERT INTO llm_calls(call_key,prompt_id,client,model,ts,is_subagent,status) "
            "VALUES('c1','p1','claude-code','m',NULL,1,'error')"
        )
        self.conn.execute(
            "INSERT INTO tool_calls(call_key,prompt_id,status,name,ts) VALUES('t1','p1','error','Read',NULL)"
        )
        timeline = report.session_timeline(self.conn, "s")
        self.assertEqual(timeline["events"][1]["timestamp_known"], False)
        self.assertIn("model call failed", [e.get("error") for e in timeline["events"]])
        data = io.StringIO()
        with contextlib.redirect_stdout(data):
            report.timeline(self.conn, "s")
        self.assertIn("(subagent)", data.getvalue())
        self.assertIn("timestamp unavailable", data.getvalue())

        detail = manage.format_detail(manage.prompt_detail(self.conn, "p1"))
        self.assertIn("route    balanced -> eco (medium) escalated", detail)
        self.assertIn("rating   4/5", detail)
        self.assertIn('<p class="empty">No telemetry in this period.</p>', dashboard._bars([], 1))
        self.assertIn("/ 2.50 AIU", dashboard._bars([("x", 10, 0, 2.5)], 1, True))
        with self.assertRaisesRegex(ValueError, "at least 1"):
            dashboard.write(self.conn, 0)

    def test_dashboard_escapes_untrusted_text_and_sets_meta_csp(self):
        payload = '<img src=x onerror=alert(1)>"\''
        self.prompt(started="2026-01-01T00:00:00.000Z", status="done", model=payload, repo=payload)
        content = dashboard._render(self.conn, 36500, "2026-01-02T00:00:00Z")
        self.assertNotIn("<img src=x", content)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", content)
        self.assertIn('http-equiv="Content-Security-Policy"', content)
        self.assertIn("default-src 'none'", content)
        self.assertNotIn("script-src", content)

    def test_report_session_and_recent_error_boundaries(self):
        with self.assertRaisesRegex(ValueError, "no session matches"):
            report._resolve_session(self.conn, "missing")
        for session_id in ("same-a", "same-b"):
            db.upsert_session(self.conn, session_id, "claude-code")
        with self.assertRaisesRegex(ValueError, "more than one"):
            report._resolve_session(self.conn, "same-")

        self.home.mkdir(parents=True, exist_ok=True)
        path = self.home / "errors.log"
        path.write_bytes(b"partial-first\nshort\n" + b"x" * 300 + b"\n" + b"y" * 30 + b"\n")
        lines = report._recent_errors(str(path), limit=2, max_bytes=100, line_length=20)
        # The 100-byte window starts mid-line: that cut line is kept (marked "...")
        # and listed after the newest whole line, because fewer than `limit` newer lines exist.
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "y" * 17 + "...")  # newest, truncated to line_length
        self.assertTrue(lines[1].startswith("..."))  # cut line
        self.assertTrue(lines[1].endswith("..."))
        self.assertEqual([len(line) for line in lines], [20, 20])

    def test_hook_keeps_failure_from_escaping(self):
        with mock.patch("prompt_telemetry.claude.handle_hook", side_effect=RuntimeError("bad hook")), \
                mock.patch("prompt_telemetry.db.log_error") as logged, \
                mock.patch("sys.stdin", io.StringIO('{"session_id":"s"}')):
            self.assertEqual(hook.run(["claude"]), 0)
        logged.assert_called_once()
        self.assertIn("bad hook", logged.call_args.args[0])

    def test_hook_jsonl_and_summary_branches(self):
        from prompt_telemetry import settings

        with mock.patch.object(settings, "enabled", return_value=False):
            self.assertEqual(hook.run(["claude"]), 0)

        with mock.patch.object(settings, "store", return_value="jsonl"), \
                mock.patch("prompt_telemetry.jsonl_store.handle_claude_hook") as handle, \
                mock.patch("sys.stdin", io.StringIO("{}")):
            self.assertEqual(hook.run(["claude"]), 0)
        handle.assert_called_once_with({})

        with mock.patch.object(settings, "store", return_value="jsonl"), \
                mock.patch.object(settings, "summary_formats", return_value=["md"]), \
                mock.patch("prompt_telemetry.summary.refresh_auto") as refresh, \
                mock.patch("sys.stdin", io.StringIO(
                    '{"hook_event_name":"Stop"}',
                )):
            self.assertEqual(hook.run(["copilot", "agentStop"]), 0)
        refresh.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
