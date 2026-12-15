import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import recording_on  # noqa: F401

from promptsuite_telemetry import copilot, db, report

FIXTURES = Path(__file__).parent / "fixtures" / "copilot_otel"


class CopilotCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.mp = mock.patch.dict(os.environ, {
            "PROMPTSUITE_TELEMETRY_HOME": str(Path(self.tmp.name) / "home"),
            "COPILOT_OTEL_FILE_EXPORTER_PATH": "",
        })
        self.mp.start()
        self.addCleanup(self.mp.stop)
        self.conn = db.connect()
        self.addCleanup(self._close_connection)

    def _close_connection(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def test_otlp_json_fixture_preserves_supported_aliases(self):
        path = FIXTURES / "otlp-json.jsonl"
        self.assertEqual(copilot.import_file(self.conn, str(path)), 1)
        row = self.conn.execute(
            "SELECT status, llm_call_count, input_tokens, output_tokens, "
            "cache_read_tokens, cache_write_tokens, model, session_id FROM prompts"
        ).fetchone()
        self.assertEqual(
            row,
            ("done", 1, 350, 80, 600, 50, "fixture-model", "fixture-otlp"),
        )
        self.assertEqual(
            self.conn.execute("SELECT status FROM llm_calls").fetchone()[0],
            "unknown",
        )

    def test_flat_sdk_fixture_preserves_supported_aliases(self):
        path = FIXTURES / "flat-sdk.jsonl"
        self.assertEqual(copilot.import_file(self.conn, str(path)), 2)
        row = self.conn.execute(
            "SELECT status, llm_call_count, input_tokens, output_tokens, "
            "cache_read_tokens, cache_write_tokens, model, session_id FROM prompts"
        ).fetchone()
        self.assertEqual(
            row,
            ("done", 1, 375, 70, 500, 25, "fixture-model-flat", "fixture-flat"),
        )

    def test_execute_tool_timing_and_error_status_are_imported(self):
        span = {
            "context": {"traceId": "tool-trace", "spanId": "tool-span"},
            "name": "execute_tool Bash",
            "start_time": "2027-01-15T08:00:10Z",
            "end_time": "2027-01-15T08:00:10.500Z",
            "status": {"code": "ERROR"},
            "attributes": {
                "gen_ai.operation.name": "execute_tool",
                "gen_ai.conversation.id": "tool-session",
                "gen_ai.tool.name": "Bash",
            },
        }
        copilot._handle_batch(self.conn, [json.dumps(span)], copilot.CLI, {"bad": 0, "unknown": 0})
        self.assertEqual(
            self.conn.execute(
                "SELECT status, name, ts, ended_at, duration_ms FROM tool_calls"
            ).fetchone(),
            ("error", "Bash", "2027-01-15T08:00:10.000Z",
             "2027-01-15T08:00:10.500Z", 500),
        )

    def test_missing_source_start_preserves_unknown_event_timestamp(self):
        spans = [
             {
                 "context": {"traceId": "missing-chat-trace", "spanId": "missing-chat-span"},
                 "name": "chat fixture-model",
                 "status": {"code": "OK"},
                 "attributes": {
                     "gen_ai.operation.name": "chat",
                     "gen_ai.conversation.id": "missing-chat-session",
                 },
             },
             {
                 "context": {"traceId": "missing-tool-trace", "spanId": "missing-tool-span"},
                 "name": "execute_tool Read",
                 "status": {"code": "OK"},
                 "attributes": {
                     "gen_ai.operation.name": "execute_tool",
                     "gen_ai.conversation.id": "missing-tool-session",
                     "gen_ai.tool.name": "Read",
                 },
             },
        ]
        copilot._handle_batch(
             self.conn, [json.dumps(span) for span in spans], copilot.CLI,
             {"bad": 0, "unknown": 0},
        )
        self.assertEqual(
             self.conn.execute("SELECT ts FROM llm_calls").fetchone(),
             (None,),
        )
        self.assertEqual(
             self.conn.execute("SELECT ts FROM tool_calls").fetchone(),
             (None,),
        )

    def test_malformed_shapes_are_logged_and_valid_records_continue(self):
        with mock.patch.object(db, "log_error") as log_error:
            self.assertEqual(
                copilot.import_file(self.conn, str(FIXTURES / "malformed-shapes.jsonl")),
                7,
            )
        row = self.conn.execute(
            "SELECT status, llm_call_count, input_tokens, output_tokens FROM prompts"
        ).fetchone()
        self.assertEqual(row, ("open", 1, 12, 3))
        log_error.assert_called_once()
        message = log_error.call_args.args[0]
        self.assertIn("5 unknown shapes", message)
        self.assertIn("1 unparsable lines", message)

    def test_iter_spans_ignores_known_non_span_otlp_roots(self):
        counters = {"unknown": 0}
        spans = list(copilot.iter_spans(
            {"resourceMetrics": None, "resourceLogs": "ignored"},
            counters,
        ))
        self.assertEqual(spans, [])
        self.assertEqual(counters, {"unknown": 0})

    def test_parser_rejects_objects_without_trace_and_span_ids(self):
        counters = {"unknown": 0}
        self.assertEqual(
            list(copilot.iter_spans({"name": "span-shaped object"}, counters)),
            [],
        )
        self.assertEqual(counters, {"unknown": 1})

    def test_parser_rejects_primitive_spans_and_contexts(self):
        counters = {"unknown": 0}
        self.assertEqual(
            list(copilot.iter_spans({"context": 42}, counters)),
            [],
        )
        self.assertEqual(counters, {"unknown": 1})
        self.assertIsNone(copilot.normalize_span(None))

    def test_doctor_shows_latest_bounded_errors_with_action(self):
        fixture_errors = [
            json.dumps({"message": f"failure-{i}", "padding": "x" * 300})
            for i in range(4)
        ]
        path = Path(db.error_log_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(f"2026-12-06T00:00:0{i}Z {v}" for i, v in enumerate(fixture_errors)))

        errors = report._recent_errors(str(path))
        self.assertEqual(len(errors), 3)
        self.assertTrue(all(len(line) <= 240 for line in errors))
        self.assertIn("failure-3", errors[0])
        self.assertNotIn("failure-0", "\n".join(errors))

    def test_recent_errors_skips_blank_lines_before_limiting(self):
        path = Path(db.error_log_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("err-1\nerr-2\nerr-3\n\n\n  \n")
        self.assertEqual(report._recent_errors(str(path)), ["err-3", "err-2", "err-1"])

    def test_recent_errors_keeps_a_last_line_longer_than_the_read_window(self):
        path = Path(db.error_log_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old\n" + "y" * 100 + " giant-failure\n")
        errors = report._recent_errors(str(path), max_bytes=50)
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("..."))
        self.assertIn("giant-failure", errors[0])

    def test_doctor_output_lists_recent_errors_latest_first(self):
        import io
        from contextlib import redirect_stdout

        db.log_error("old failure")
        db.log_error("new failure " + "x" * 500)
        output = io.StringIO()
        with redirect_stdout(output):
            report.doctor(lambda: self.conn)

        text = output.getvalue()
        self.assertIn("WARN recent telemetry errors (2 shown, latest first)", text)
        self.assertLess(text.index("new failure"), text.index("old failure"))
        self.assertIn(f"full log: {db.error_log_path()}", text)
        self.assertIn("next: fix the reported source/config", text)
        self.assertNotIn("x" * 300, text)

    def test_doctor_reports_an_unreadable_error_log(self):
        with mock.patch.object(report, "_recent_errors", side_effect=PermissionError("denied")), \
                mock.patch("builtins.print") as printed:
            report.doctor(lambda: self.conn)
        output = "\n".join(str(call.args[0]) for call in printed.call_args_list)
        self.assertIn("WARN cannot read recent telemetry errors: denied", output)
        self.assertIn("next: check access to", output)

    def test_doctor_shows_errors_even_when_the_database_is_missing(self):
        db.log_error("import failed before database initialization")
        self._close_connection()
        Path(db.db_path()).unlink()
        import io
        from contextlib import redirect_stdout

        output = io.StringIO()
        with redirect_stdout(output):
            report.doctor(db.connect)
        self.assertIn("WARN db missing", output.getvalue())
        self.assertIn("import failed before database initialization", output.getvalue())

    def test_doctor_shows_errors_with_jsonl_fallback(self):
        db.log_error("sqlite unavailable")
        import io
        from contextlib import redirect_stdout

        output = io.StringIO()
        with mock.patch("promptsuite_telemetry.settings.store", return_value="jsonl"), \
                mock.patch("promptsuite_telemetry.settings.sqlite_available", return_value=False), \
                redirect_stdout(output):
            report.doctor(db.connect)
        self.assertIn("WARN storage: JSONL fallback", output.getvalue())
        self.assertIn("sqlite unavailable", output.getvalue())


if __name__ == "__main__":
    unittest.main()
