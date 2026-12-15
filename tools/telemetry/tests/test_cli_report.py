import contextlib
import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)
from test_promptsuite_telemetry import Patcher, claude_entry, run_hook, wjsonl

from promptsuite_telemetry import claude, cli, db, report

POSIX = os.name != "nt"


def run_cli(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cli.main(argv)
    return rc, out.getvalue()


class CliReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmp_path = Path(self.tmp.name)
        self.mp = Patcher()
        self.addCleanup(self.mp.stop)
        self.mp.setenv("PROMPTSUITE_TELEMETRY_HOME", str(self.tmp_path / "home"))
        self.mp.setenv("HOME", str(self.tmp_path / "userhome"))
        self.mp.setenv("USERPROFILE", str(self.tmp_path / "userhome"))  # what expanduser reads on Windows
        os.environ.pop("COPILOT_OTEL_FILE_EXPORTER_PATH", None)

    def seed_claude_prompt(self):
        tp = self.tmp_path / "t.jsonl"
        base = {"session_id": "s1", "transcript_path": str(tp), "cwd": str(self.tmp_path)}
        run_hook(self.mp, ["claude"], {**base, "hook_event_name": "UserPromptSubmit",
                                       "prompt_id": "p1", "prompt": "hello"})
        wjsonl(tp, [claude_entry("m1", "r1", db.now_iso(), 10, ["t1"])])
        run_hook(self.mp, ["claude"], {**base, "hook_event_name": "Stop", "prompt_id": "p1"})
        return tp

    def test_init_prints_all_snippets_and_creates_db(self):
        rc, out = run_cli(["init"])
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(db.db_path()))
        if POSIX:  # Windows has no POSIX modes; ACLs on the profile folder keep files private
            self.assertEqual(os.stat(db.db_path()).st_mode & 0o077, 0)
        for text in ("UserPromptSubmit", "COPILOT_OTEL_FILE_EXPORTER_PATH", "github.copilot.chat.otel.enabled",
                     "userPromptSubmitted", "promptsuite_telemetry"):
            self.assertIn(text, out)

    def test_init_flags_select_snippets(self):
        _, out = run_cli(["init", "--claude"])
        self.assertIn("UserPromptSubmit", out)
        self.assertNotIn("COPILOT_OTEL_FILE_EXPORTER_PATH", out)
        _, out = run_cli(["init", "--copilot"])
        self.assertNotIn("UserPromptSubmit", out)
        self.assertIn("COPILOT_OTEL_FILE_EXPORTER_PATH", out)

    def test_hook_dispatch_never_fails(self):
        with mock.patch.object(sys, "stdin", io.StringIO("not json")):
            self.assertEqual(cli.main(["hook", "claude"]), 0)

    def test_stats_for_every_grouping(self):
        run_cli(["init"])
        self.seed_claude_prompt()
        for by in ("day", "repo", "model", "client"):
            rc, out = run_cli(["stats", "--days", "1", "--by", by])
            self.assertEqual(rc, 0)
            self.assertIn(by, out.splitlines()[0])
            self.assertIn("Tokens are input + output", out)
            self.assertNotIn("usd", out.lower())
        self.assertIn("claude-code", run_cli(["stats", "--by", "client"])[1])

    def test_tail_lists_prompt(self):
        run_cli(["init"])
        self.seed_claude_prompt()
        _, out = run_cli(["tail", "-n", "5"])
        self.assertIn("claude-code", out)
        self.assertIn("hello", out)

    def test_tail_limit_alias_and_no_subcommand_prints_help(self):
        run_cli(["init"])
        self.seed_claude_prompt()
        _, out = run_cli(["tail", "--limit", "5"])
        self.assertIn("hello", out)
        rc, out = run_cli([])
        self.assertEqual(rc, 0)
        self.assertIn("usage:", out)

    def test_tail_json_matches_tail_keys(self):
        run_cli(["init"])
        self.seed_claude_prompt()
        rc, out = run_cli(["tail", "-n", "5", "--json"])
        rows = json.loads(out)
        self.assertEqual(rc, 0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(tuple(rows[0]), report.TAIL_KEYS)
        self.assertEqual(rows[0]["prompt_preview"], "hello")
        self.assertEqual(json.loads(run_cli(["tail", "--json"])[1])[0]["prompt_id"], rows[0]["prompt_id"])

    def test_tail_json_empty_and_missing_token_parts(self):
        run_cli(["init"])
        self.assertEqual(json.loads(run_cli(["tail", "--json"])[1]), [])
        recs = report.tail_records([{"prompt_id": "a", "input_tokens": 3, "output_tokens": 4},
                                    {"prompt_id": "b"}])
        self.assertEqual([r["total_tokens"] for r in recs], [7, None])

    def test_tail_on_empty_db(self):
        run_cli(["init"])
        _, out = run_cli(["tail"])
        self.assertIn("started_utc", out)

    def test_timeline_lists_session_events_chronologically(self):
        run_cli(["init"])
        conn = db.connect()
        db.upsert_session(conn, "session-abc", "claude-code", "2026-01-01T10:00:00Z")
        conn.execute(
            "INSERT INTO prompts (prompt_id, session_id, client, started_at, ended_at, latency_ms, "
            "status, prompt_preview, error_type) VALUES "
            "('p1','session-abc','claude-code','2026-01-01T10:00:00Z',"
            "'2026-01-01T10:00:03Z',3000,'error','fix the build','rate_limit')",
        )
        db.upsert_call(conn, {
            "call_key": "call-1", "prompt_id": "p1", "client": "claude-code",
            "model": "claude-test", "ts": "2026-01-01T10:00:01Z", "duration_ms": 750,
            "input_tokens": 100, "output_tokens": 20, "status": "error",
        })
        conn.execute(
            "INSERT INTO tool_calls (call_key, prompt_id, status, name, ts, ended_at, duration_ms) "
            "VALUES ('tool-1','p1','error','Bash','2026-01-01T10:00:02Z',"
            "'2026-01-01T10:00:02.500Z',500)",
        )
        db.recompute_prompt(conn, "p1")
        conn.close()

        rc, out = run_cli(["timeline", "session-a", "--json"])

        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["session"]["session_id"], "session-abc")
        self.assertEqual([e["type"] for e in data["events"]],
                         ["prompt", "model_call", "tool_call"])
        self.assertEqual(data["events"][0]["error"], "rate_limit")
        self.assertEqual(data["events"][1]["duration_ms"], 750)
        self.assertEqual(data["events"][1]["error"], "model call failed")
        self.assertEqual((data["events"][2]["status"], data["events"][2]["error"]),
                         ("error", "tool failed"))

    def test_timeline_table_marks_unknown_event_time_and_resolves_uniquely(self):
        run_cli(["init"])
        conn = db.connect()
        db.upsert_session(conn, "s1", "claude-code", "2026-01-01T00:00:00Z")
        conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, status) "
                     "VALUES ('p1','s1','claude-code','2026-01-01T00:00:00Z','done')")
        conn.execute("INSERT INTO tool_calls (call_key, prompt_id, name) VALUES ('t1','p1','Read')")
        conn.close()
        rc, out = run_cli(["timeline", "s"])
        self.assertEqual(rc, 0)
        self.assertIn("* timestamp unavailable", out)
        self.assertIn("2026-01-01T00:00:00Z*", out)

        conn = db.connect()
        db.upsert_session(conn, "s2", "claude-code")
        conn.close()
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.assertEqual(cli.main(["timeline", "s"]), 2)
        self.assertIn("matches more than one session", errors.getvalue())

    def test_claude_timeline_model_call_reports_success_status(self):
        run_cli(["init"])
        self.seed_claude_prompt()
        rc, out = run_cli(["timeline", "s1", "--json"])
        self.assertEqual(rc, 0)
        model = next(event for event in json.loads(out)["events"]
                     if event["type"] == "model_call")
        self.assertEqual(model["status"], "ok")

    def test_dashboard_generates_private_self_contained_report(self):
        run_cli(["init"])
        self.seed_claude_prompt()
        conn = db.connect()
        conn.execute("UPDATE tool_calls SET status='error'")
        conn.close()
        output = self.tmp_path / "report.html"

        rc, out = run_cli(["dashboard", "--days", "1", "--output", str(output)])

        self.assertEqual(rc, 0)
        self.assertIn(str(output.resolve()), out)
        if POSIX:  # Windows has no POSIX modes; ACLs on the profile folder keep files private
            self.assertEqual(output.stat().st_mode & 0o077, 0)
        html = output.read_text()
        self.assertNotIn("$", html.split("</style>")[1])
        for text in ("PromptSuite Telemetry Dashboard", "Tokens by day", "Tokens by repo",
                     "Tokens by model", "Latency p95", "Tool failure rate", "100.0%",
                     "claude-code"):
            self.assertIn(text, html)
        self.assertNotIn("<script", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    def test_dashboard_tracks_claude_tool_result(self):
        run_cli(["init"])
        transcript = self.seed_claude_prompt()
        with open(transcript, "a") as f:
            f.write('{"type":"user","sessionId":"s1","timestamp":"%s","message":{"content":'
                    '[{"type":"tool_result","tool_use_id":"t1","is_error":true}]}}\n' % db.now_iso())
        base = {"session_id": "s1", "transcript_path": str(transcript)}
        run_hook(self.mp, ["claude"], {**base, "hook_event_name": "Stop", "prompt_id": "p1"})
        conn = db.connect()
        row = conn.execute(
            "SELECT status, ts, ended_at, duration_ms FROM tool_calls WHERE call_key='t1'"
        ).fetchone()
        self.assertEqual(row[0], "error")
        self.assertIsNotNone(row[1])
        self.assertIsNotNone(row[2])
        self.assertGreaterEqual(row[3], 0)
        conn.close()

    def test_import_copilot_missing_file_reports_zero(self):
        run_cli(["init"])
        _, out = run_cli(["import", "copilot", str(self.tmp_path / "none.jsonl")])
        self.assertIn("imported 0 new lines", out)

    def test_rescan_reparses_transcript_and_is_idempotent(self):
        run_cli(["init"])
        self.seed_claude_prompt()
        conn = db.connect()
        before = conn.execute("SELECT input_tokens, output_tokens, llm_call_count FROM prompts").fetchone()
        conn.close()
        _, out = run_cli(["rescan", "--all"])
        self.assertIn("rescan complete", out)
        conn = db.connect()
        after = conn.execute("SELECT input_tokens, output_tokens, llm_call_count FROM prompts").fetchone()
        conn.close()
        self.assertEqual(before, after)

    def test_rescan_keeps_latency_of_prompts_without_model_calls(self):
        run_cli(["init"])
        conn = db.connect()
        conn.execute("INSERT INTO sessions (session_id, client, started_at) VALUES ('s9', 'claude-code', '2026-01-01T00:00:00Z')")
        conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, ended_at, latency_ms, status) "
                     "VALUES ('old', 's9', 'claude-code', '2026-01-01T00:00:00Z', '2026-01-01T00:00:02Z', 2000, 'aborted'),"
                     " ('open', 's9', 'claude-code', '2026-01-02T00:00:00Z', NULL, NULL, 'open')")
        report.rescan(conn)
        rows = conn.execute("SELECT prompt_id, ended_at, latency_ms, status FROM prompts WHERE session_id='s9' "
                            "ORDER BY prompt_id").fetchall()
        conn.close()
        self.assertEqual(rows, [("old", "2026-01-01T00:00:02Z", 2000, "aborted"), ("open", None, None, "open")])

    def test_rescan_skips_missing_source_files(self):
        run_cli(["init"])
        conn = db.connect()
        conn.execute(
            "INSERT INTO file_offsets(path, kind) VALUES (?, 'claude_transcript')",
            (str(self.tmp_path / "missing.jsonl"),),
        )
        report.rescan(conn)
        conn.close()

    def test_report_sync_logs_import_errors(self):
        conn = db.connect()
        with mock.patch.object(report.copilot, "import_all", side_effect=OSError("unreadable")), \
                mock.patch.object(report.db, "log_error") as log_error:
            report.sync(conn)
        conn.close()
        log_error.assert_called_once()
        self.assertIn("import before report", log_error.call_args.args[0])

    def test_doctor_without_db(self):
        _, out = run_cli(["doctor"])
        self.assertIn("WARN db missing", out)

    def test_doctor_checks_the_sqlite_version(self):
        import sqlite3
        _, out = run_cli(["doctor"])
        self.assertIn(f"ok   storage: SQLite {sqlite3.sqlite_version}", out)
        with mock.patch.object(sqlite3, "sqlite_version_info", (3, 24, 0)), \
                mock.patch.object(sqlite3, "sqlite_version", "3.24.0"):
            _, out = run_cli(["doctor"])
        self.assertIn("WARN storage: SQLite 3.24.0: needs 3.25+", out)
        self.assertIn("uv python install", out)

    def test_doctor_reports_setup_state(self):
        run_cli(["init"])
        otel = db.otel_dir()
        os.makedirs(otel, exist_ok=True)
        Path(otel, "copilot-cli.jsonl").write_text("{}\n")
        claude_dir = self.tmp_path / "userhome" / ".claude"
        claude_dir.mkdir(parents=True)
        (claude_dir / "settings.json").write_text(json.dumps(cli.CLAUDE_HOOKS))
        db.log_error("boom")
        conn = db.connect()
        conn.execute("INSERT INTO sessions(session_id, client, started_at) VALUES ('s','copilot-cli',?)",
                     (db.now_iso(),))
        conn.execute("INSERT INTO prompts(prompt_id, session_id, client, started_at, status) "
                     "VALUES ('cph:1','s','copilot-cli',?, 'aborted')", (db.now_iso(),))
        conn.commit()
        conn.close()
        self.mp.setenv("COPILOT_OTEL_FILE_EXPORTER_PATH", f"{otel}/copilot-cli.jsonl")
        _, out = run_cli(["doctor"])
        self.assertIn("ok   Claude hooks", out)
        self.assertIn("copilot-cli.jsonl", out)
        self.assertIn("never matched an OTel trace", out)
        self.assertIn("WARN recent telemetry errors (1 shown, latest first)", out)
        self.assertIn("boom", out)
        self.assertIn("next: fix the reported source/config", out)

    def test_doctor_flags_missing_otel_and_hooks(self):
        run_cli(["init"])
        conn = db.connect()
        conn.execute("INSERT INTO sessions(session_id, client, started_at) VALUES ('s','claude-code',?)",
                     (db.now_iso(),))
        conn.execute("INSERT INTO prompts(prompt_id, session_id, client, started_at, status) "
                     "VALUES ('p9','s','claude-code',?, 'done')", (db.now_iso(),))
        conn.execute("INSERT INTO llm_calls(call_key, prompt_id, client, model, ts) "
                     "VALUES ('c9','p9','claude-code','mystery-model',?)", (db.now_iso(),))
        conn.commit()
        conn.close()
        _, out = run_cli(["doctor"])
        self.assertNotIn("price", out)
        self.assertIn("no Copilot OTel files found", out)
        self.assertIn("WARN Claude hooks", out)

    def test_table_formats_empty_and_none_values(self):
        self.assertEqual(report._table(["a", "bb"], []), "a  bb")
        self.assertEqual(report._table(["a"], [[None], ["xyz"]]).splitlines()[1].strip(), "")

    def test_module_entrypoint_runs_main(self):
        with mock.patch.object(sys, "argv", ["promptsuite_telemetry", "init", "--claude"]), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
            runpy.run_module("promptsuite_telemetry", run_name="__main__")
        self.assertEqual(cm.exception.code, 0)

    def test_git_info_without_directory(self):
        self.assertEqual(claude.git_info(None), (None, None))


if __name__ == "__main__":
    unittest.main()


class HookOnlyCopilotVisibleTests(unittest.TestCase):
    """Copilot prompts known only from the hook (OTel exporter off) must show up once they time out."""

    def test_aborted_hook_prompt_in_tail_but_open_one_hidden(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_HOME": tmp}):
            conn = db.connect()
            conn.execute("INSERT INTO sessions(session_id, client, started_at) VALUES ('s','copilot-cli',?)",
                         (db.now_iso(),))
            for pid, status in (("cph:s:1", "aborted"), ("cph:s:2", "open")):
                conn.execute("INSERT INTO prompts(prompt_id, session_id, client, started_at, status, prompt_preview)"
                             " VALUES (?,'s','copilot-cli',?,?,?)", (pid, db.now_iso(), status, "hi " + pid))
            conn.commit()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                report.tail(conn)
            conn.close()
            self.assertIn("cph:s:1", out.getvalue())
            self.assertNotIn("cph:s:2", out.getvalue())
