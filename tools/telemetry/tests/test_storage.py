"""Tests for 1.5.0: recording on/off, the prompts.jsonl fallback store, summaries and Markdown export."""
import io
import json
import os
import time
from datetime import date
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)
from test_manage import DataCase, ago

from promptsuite_telemetry import (
    claude,
    copilot,
    db,
    hook,
    jsonl_store,
    manage,
    report,
    settings,
    statusline,
    summary,
)

POSIX = os.name != "nt"

ROUTE = "Done.\n\n↳ balanced → eco · Haiku 5.5 · low · rename only · saved ~90% (est.)"


def assistant(ts, mid="m1", model="claude-sonnet-5-5", inp=1000, out=100, tools=(), text=None, side=False):
    content = [{"type": "tool_use", "id": t, "name": "Bash"} for t in tools]
    if text:
        content.append({"type": "text", "text": text})
    return {"type": "assistant", "sessionId": "s1", "requestId": f"r-{mid}", "timestamp": ts, "isSidechain": side,
            "message": {"id": mid, "model": model, "content": content,
                        "usage": {"input_tokens": inp, "output_tokens": out}}}


def tool_result(ts, tid, error=False):
    return {"type": "user", "timestamp": ts,
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "is_error": error}]}}


def write_lines(path, entries, mode="w"):
    with open(path, mode) as f:
        for e in entries:
            f.write((e if isinstance(e, str) else json.dumps(e)) + "\n")


class SettingsTests(DataCase):
    def test_on_off_periods_and_recording_at(self):
        self.assertTrue(settings.enabled())
        self.assertFalse(settings.set_enabled(True))  # already on
        self.assertTrue(settings.set_enabled(False))
        self.assertFalse(settings.enabled())
        self.assertFalse(settings.set_enabled(False))
        start = settings.off_periods()[0][0]
        self.assertIsNone(settings.off_periods()[0][1])
        self.assertFalse(settings.recording_at(db.add_seconds(start, 1)))
        self.assertTrue(settings.recording_at(db.add_seconds(start, -1)))
        self.assertTrue(settings.recording_at(None))
        self.assertTrue(settings.set_enabled(True))
        end = settings.off_periods()[0][1]
        self.assertTrue(settings.recording_at(db.add_seconds(end, 1)))
        if POSIX:  # Windows has no POSIX modes; ACLs on the profile folder keep files private
            self.assertEqual(os.stat(settings.config_path()).st_mode & 0o777, 0o600)

    def test_bad_config_and_unknown_keys(self):
        db.ensure_dirs()
        with open(settings.config_path(), "w") as f:
            f.write("[1, 2]")
        self.assertEqual(settings.load(), {})
        with open(settings.config_path(), "w") as f:
            f.write("{bad")
        self.assertEqual(settings.load(), {})
        settings.save({"mine": 1, "off_periods": [["x"], "y"], "summary": "md"})
        self.assertEqual(settings.off_periods(), [])
        self.assertEqual(settings.summary_formats(), ["md"])
        settings.set_summary_formats(["json", "md", "pdf"])
        self.assertEqual(settings.load()["summary"], ["md", "json"])
        self.assertEqual(settings.load()["mine"], 1)
        settings.save({"summary": 3})
        self.assertEqual(settings.summary_formats(), [])

    def test_store_selection(self):
        self.assertEqual(settings.store(), "sqlite")
        with mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_STORE": " JSONL "}):
            self.assertEqual(settings.store(), "jsonl")
        with mock.patch.object(db, "sqlite3", None):
            self.assertFalse(settings.sqlite_available())
            self.assertEqual(settings.store(), "jsonl")


class OffTests(DataCase):
    def test_cli_on_off_status(self):
        rc, out, _ = self.cli(["off"])
        self.assertEqual(rc, 0)
        self.assertIn("recording is off", out)
        self.assertIn("(no change)", self.cli(["off"])[1])
        out = self.cli(["status"])[1]
        self.assertIn("recording: off", out)
        self.assertIn("storage:   sqlite", out)
        self.assertIn("summary:   off", out)
        with mock.patch.object(db, "sqlite3", None):
            self.assertIn("(no sqlite3 module)", self.cli(["status"])[1])
        self.assertEqual(self.cli(["on"])[1].strip(), "recording is on")

    def test_hook_does_nothing_while_off(self):
        settings.set_enabled(False)
        with mock.patch.object(claude, "handle_hook") as h, mock.patch("sys.stdin", io.StringIO("{}")):
            self.assertEqual(hook.run(["claude"]), 0)
        h.assert_not_called()

    def test_claude_entries_in_off_period_are_skipped(self):
        self.prompt("p1", ago(1))
        t0 = ago(0.5)
        settings.save({"enabled": True, "off_periods": [[db.add_seconds(t0, -10), db.add_seconds(t0, 10)]]})
        tp = self.tmp / "t.jsonl"
        write_lines(tp, [assistant(db.add_seconds(t0, -60), "m0", tools=["tu0"]),
                         assistant(t0, "m1", tools=["tu1"]), tool_result(db.add_seconds(t0, 1), "tu0"),
                         assistant(db.add_seconds(t0, 60), "m2")])
        claude.ingest_transcript(self.conn, str(tp), forced_prompt="p1", forced_session="s1")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0], 2)
        self.assertEqual(self.conn.execute("SELECT status FROM tool_calls").fetchone()[0], "unknown")

    def test_copilot_spans_in_off_period_are_skipped(self):
        now_ns = time.time_ns()
        settings.save({"enabled": True, "off_periods": [[db.add_seconds(db.now_iso(), -5), None]]})

        def span(sid, start_ns):
            return {"traceId": sid * 32, "spanId": sid, "name": "invoke_agent",
                    "startTimeUnixNano": str(start_ns), "endTimeUnixNano": str(start_ns + 1000),
                    "attributes": [{"key": "gen_ai.operation.name", "value": {"stringValue": "invoke_agent"}}]}
        f = self.tmp / "copilot-cli.jsonl"
        f.write_text(json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [
            span("a", now_ns - 3600 * 10**9), span("b", now_ns)]}]}]}) + "\n")
        copilot.import_all(self.conn, [str(f)])
        traces = {r[0] for r in self.conn.execute("SELECT trace_id FROM otel_roots")}
        self.assertEqual(traces, {"a" * 32})


class JsonlCase(DataCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_STORE": "jsonl"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tp = self.tmp / "transcript.jsonl"
        self.tp.write_text("")

    def fire(self, event, sid="s1", **extra):
        payload = {"session_id": sid, "hook_event_name": event, "transcript_path": str(self.tp), **extra}
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                mock.patch.object(jsonl_store, "git_info", return_value=("repo-x", "main")):
            return hook.run(["claude"])

    def turn(self, prompt="hi", calls=1, sid="s1", text=None):
        self.fire("UserPromptSubmit", sid=sid, prompt=prompt)
        now = db.now_iso()
        entries = [assistant(now, f"m{time.time_ns()}{i}", tools=[f"tu{time.time_ns()}{i}"], text=text)
                   for i in range(calls)]
        entries.append(tool_result(now, entries[0]["message"]["content"][0]["id"], error=True))
        write_lines(self.tp, entries, "a")
        self.fire("Stop", sid=sid)


class JsonlStoreTests(JsonlCase):
    def test_hook_flow_records_prompt(self):
        self.turn("hello world", calls=2, text=ROUTE)
        recs = jsonl_store.read_records()
        self.assertEqual(len(recs), 1)
        r = recs[0]
        self.assertEqual((r["status"], r["llm_call_count"], r["tool_call_count"]), ("done", 2, 2))
        self.assertEqual((r["repo"], r["git_branch"], r["input_tokens"]), ("repo-x", "main", 2000))
        self.assertNotIn("cost_usd", r)
        self.assertEqual(sorted(t["status"] for t in r["tools"]), ["error", "unknown"])
        self.assertFalse([k for k in r if k.startswith("route_")])
        if POSIX:  # Windows has no POSIX modes; ACLs on the profile folder keep files private
            self.assertEqual(os.stat(jsonl_store.records_path()).st_mode & 0o777, 0o600)

    def test_abort_subagent_session_end_and_guards(self):
        self.fire("UserPromptSubmit", prompt="one")
        self.fire("UserPromptSubmit", prompt="two")  # first one aborted
        sub = self.tmp / "agent.jsonl"
        write_lines(sub, [assistant(db.now_iso(), "sub1", side=True), "not json", "[1]"])
        self.fire("SubagentStop", agent_transcript_path=str(sub))
        self.fire("SessionEnd")
        self.fire("Stop")  # nothing open: ignored
        self.fire("Stop", sid="")  # no session id
        jsonl_store.handle_claude_hook({"sessionId": "copilot"})
        jsonl_store.handle_claude_hook("bad")
        recs = jsonl_store.read_records()
        self.assertEqual([r["status"] for r in recs], ["aborted", "session_ended"])
        self.assertEqual(recs[1]["calls"][0]["is_subagent"], 1)
        self.assertEqual(recs[0]["input_tokens"], 0)

    def test_stop_waits_briefly_then_finishes_without_calls(self):
        self.fire("UserPromptSubmit", prompt="x")
        with mock.patch.object(jsonl_store.time, "monotonic", side_effect=[0, 0, 10]), \
                mock.patch.object(jsonl_store.time, "sleep") as sleep:
            self.fire("Stop")
        sleep.assert_called_once()
        self.assertEqual(jsonl_store.read_records()[0]["llm_call_count"], 0)

    def test_stop_sleeps_without_the_lock_and_a_new_prompt_finishes_it_as_done(self):
        self.fire("UserPromptSubmit", prompt="x")
        first = jsonl_store._load_state()["open"]["s1"]["prompt_id"]
        held = []

        def next_prompt(_):  # runs while Stop sleeps: it must be able to take the lock
            held.append(True)
            self.fire("UserPromptSubmit", prompt="y")

        with mock.patch.object(jsonl_store.time, "monotonic", side_effect=[0, 0, 0, 0, 10]), \
                mock.patch.object(jsonl_store.time, "sleep", side_effect=next_prompt):
            self.fire("Stop")
        self.assertEqual(held, [True])
        recs = jsonl_store.read_records()
        self.assertEqual([(r["prompt_id"], r["status"]) for r in recs], [(first, "done")])
        self.assertEqual(len(jsonl_store._load_state()["open"]), 1)  # the new prompt stays open

    def test_offsets_restart_when_file_replaced_and_skip_history(self):
        write_lines(self.tp, [assistant(ago(1), "old")])  # before the prompt: skipped
        self.turn()
        self.assertEqual(jsonl_store.read_records()[0]["llm_call_count"], 1)
        state = jsonl_store._load_state()
        self.assertIn(str(self.tp), state["offsets"])
        self.tp.write_text("")  # truncated: offset resets
        self.turn()
        self.assertEqual(len(jsonl_store.read_records()), 2)
        self.assertEqual(jsonl_store._read_new_lines(state, str(self.tmp / "missing")), [])
        with open(self.tp, "a") as f:
            f.write("partial")
        self.assertEqual(jsonl_store._read_new_lines(jsonl_store._load_state(), str(self.tp)), [])

    def test_off_period_entries_are_skipped(self):
        self.fire("UserPromptSubmit", prompt="x")
        t = db.add_seconds(db.now_iso(), 1)
        settings.save({"enabled": True, "off_periods": [[t, db.add_seconds(t, 5)]]})
        write_lines(self.tp, [assistant(db.add_seconds(t, 2), "during")])
        with mock.patch.object(jsonl_store.time, "monotonic", side_effect=[0, 10]):
            self.fire("Stop")
        self.assertEqual(jsonl_store.read_records()[0]["llm_call_count"], 0)

    def test_bad_state_and_records_are_tolerated(self):
        db.ensure_dirs()
        with open(jsonl_store._state_path(), "w") as f:
            f.write("[]")
        self.assertEqual(jsonl_store._load_state(), {"open": {}, "offsets": {}})
        write_lines(jsonl_store.records_path(), ["nope", "[]", json.dumps({"started_at": 3}),
                                                 json.dumps({"prompt_id": "a", "started_at": "2026-01-02T00:00:00Z"}),
                                                 json.dumps({"prompt_id": "b", "started_at": "2026-01-01T00:00:00Z"})])
        self.assertEqual([r["prompt_id"] for r in jsonl_store.read_records()], ["b", "a"])
        self.assertEqual([r["prompt_id"] for r in jsonl_store.read_records("2026-01-02", None)], ["a"])
        self.assertEqual(jsonl_store.read_records(None, "2026-01-01T12:00:00Z")[0]["prompt_id"], "b")

    def test_find(self):
        write_lines(jsonl_store.records_path(), [
            {"prompt_id": "cc:s1:111", "started_at": "2026-01-01T00:00:00Z"},
            {"prompt_id": "cc:s1:112", "started_at": "2026-01-01T00:00:01Z"}])
        self.assertEqual(jsonl_store.find("cc:s1:111")["prompt_id"], "cc:s1:111")
        self.assertEqual(jsonl_store.find("cc:s1:112")["prompt_id"], "cc:s1:112")
        for ref, msg in (("zz", "no prompt matches"), ("cc:s1:11", "more than one")):
            with self.subTest(ref=ref), self.assertRaisesRegex(ValueError, msg):
                jsonl_store.find(ref)

    def test_export_rows(self):
        self.turn(calls=2)
        cols, rows = jsonl_store.export_rows("prompts", include_preview=True)
        self.assertIn("prompt_preview", cols)
        self.assertEqual(len(rows), 1)
        cols, rows = jsonl_store.export_rows("calls")
        self.assertEqual(cols[:2], ["prompt_id", "client"])
        self.assertEqual(len(rows), 2)
        with self.assertRaises(ValueError):
            jsonl_store.export_rows("nope")


class JsonlCliTests(JsonlCase):
    def test_reporting_commands(self):
        self.turn("first")
        self.turn("second", sid="s2")
        rc, out, _ = self.cli(["stats", "--by", "repo"])
        self.assertEqual(rc, 0)
        self.assertIn("repo-x", out)
        self.assertIn("Tokens are input + output", out)
        self.assertEqual(len([ln for ln in self.cli(["tail", "-n", "1"])[1].splitlines() if "cc:" in ln]), 1)
        rows = json.loads(self.cli(["tail", "-n", "1", "--json"])[1])
        self.assertEqual(len(rows), 1)
        self.assertEqual(set(rows[0]), set(report.TAIL_KEYS))
        self.assertIsInstance(rows[0]["total_tokens"], int)
        pid = jsonl_store.read_records()[0]["prompt_id"]
        rc, out, _ = self.cli(["show", pid])
        self.assertEqual(rc, 0)
        self.assertIn("error 1", out)
        detail = json.loads(self.cli(["show", pid, "--json"])[1])
        self.assertEqual(detail["tools"], {"error": 1})
        self.assertEqual(self.cli(["show", "zz"])[0], 2)
        out = self.cli(["export", "--format", "md"])[1]
        self.assertTrue(out.startswith("| prompt_id |"))
        target = self.tmp / "calls.json"
        rc, _, err = self.cli(["export", "--table", "calls", "--format", "json", "-o", str(target)])
        self.assertEqual((rc, len(json.loads(target.read_text()))), (0, 2))
        self.assertIn("exported 2 rows", err)

    def test_sqlite_only_commands_explain(self):
        for argv in (["dashboard"], ["rescan", "--all"], ["feedback", "last", "3"], ["import", "copilot"]):
            with self.subTest(argv=argv[0]):
                rc, _, err = self.cli(argv)
                self.assertEqual(rc, 2)
                self.assertIn("needs SQLite", err)
        rc, _, err = self.cli(["mcp"])
        self.assertEqual(rc, 2)
        self.assertIn("needs SQLite", err)

    def test_init_and_doctor(self):
        out = self.cli(["init"])[1]
        self.assertIn("Storage: JSONL", out)
        with mock.patch.object(db, "sqlite3", None):
            self.assertIn("no sqlite3 module", self.cli(["init"])[1])
            self.assertIn("no sqlite3 module", self.cli(["doctor"])[1])
        out = self.cli(["doctor"])[1]
        self.assertIn("recording on", out)
        self.assertIn("JSONL fallback", out)

    def test_statusline(self):
        self.turn(text=ROUTE)
        out = io.StringIO()
        statusline.run(io.StringIO(json.dumps({"session_id": "s1"})), out)
        line = out.getvalue().strip()
        self.assertTrue(line.startswith("PT today 1.1K tok"), line)
        self.assertIn("session 1.1K tok", line)
        self.assertNotIn("tier", line)
        settings.set_enabled(False)
        out = io.StringIO()
        statusline.run(io.StringIO(""), out)
        self.assertEqual(out.getvalue().strip(), "PT off")

    def test_import_into_sqlite(self):
        self.turn(calls=2, text=ROUTE)
        rec = jsonl_store.read_records()[0]
        os.environ.pop("PROMPTSUITE_TELEMETRY_STORE")
        rc, out, _ = self.cli(["import", "jsonl"])
        self.assertEqual(rc, 0)
        self.assertIn("imported 1 prompts", out)
        self.assertTrue(os.path.exists(jsonl_store.records_path() + ".imported"))
        row = self.conn.execute("SELECT llm_call_count, tool_call_count, input_tokens, latency_ms FROM prompts "
                                "WHERE prompt_id=?", (rec["prompt_id"],)).fetchone()
        self.assertEqual(row[:2], (2, 2))
        self.assertEqual(row[2], rec["input_tokens"])
        self.assertEqual(row[3], rec["latency_ms"])
        self.assertEqual(self.conn.execute("SELECT repo FROM sessions").fetchone()[0], "repo-x")
        # re-running from an explicit file is safe, and bad rows are skipped
        src = jsonl_store.records_path() + ".imported"
        write_lines(src, [{"started_at": "2026-01-01T00:00:00Z"}], "a")
        self.assertIn("imported 0 prompts", self.cli(["import", "jsonl", src])[1])  # all already there
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0], 2)
        self.assertTrue(os.path.exists(src))
        # a second import keeps the first archive, and open prompts are reported, not lost
        os.environ["PROMPTSUITE_TELEMETRY_STORE"] = "jsonl"  # hooks still on JSONL, the CLI shell is not
        self.turn()
        self.fire("UserPromptSubmit", prompt="still running")
        os.environ.pop("PROMPTSUITE_TELEMETRY_STORE")
        out = self.cli(["import", "jsonl"])[1]
        self.assertIn("imported 1 prompts", out)
        self.assertIn("moved it to " + src + ".1", out)
        self.assertIn("1 prompt(s) were still open", out)
        self.assertTrue(os.path.exists(src))

    def test_doctor_hints_import_when_records_exist(self):
        self.turn()
        os.environ.pop("PROMPTSUITE_TELEMETRY_STORE")
        self.assertIn("import jsonl", self.cli(["doctor"])[1])


class SummaryTests(DataCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(report.copilot, "import_all", return_value=0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.prompt("p1", ago(0.1), preview="secret text")
        self.call("p1", "k1", ago(0.1), inp=5000)  # the larger prompt
        self.prompt("p2", ago(0.2), session="s2", client="copilot-cli")
        self.call("p2", "k2", ago(0.2), model="unknown-model")

    def test_build_and_render(self):
        s = summary.build(7)
        self.assertEqual(s["totals"]["prompts"], 2)
        self.assertNotIn("unpriced_prompts", s["totals"])
        self.assertEqual({r["client"] for r in s["by_client"]}, {"claude-code", "copilot-cli"})
        self.assertEqual(s["top_prompts"][0]["prompt_id"], "p1")
        md = summary.render(s, "md")
        self.assertIn("# PromptSuite Telemetry summary", md)
        self.assertIn("## By model", md)
        self.assertNotIn("$", md)
        self.assertNotIn("secret text", md + summary.render(s, "json"))
        self.assertEqual(json.loads(summary.render(s, "json"))["store"], "sqlite")

    def test_group_keys_and_empty(self):
        ps = [{"started_at": "2026-01-01T10:00:00Z", "session_id": "a", "client": "c", "input_tokens": 1000, "output_tokens": 50,
               "ai_units": 2.0, "latency_ms": 2000},
              {"started_at": "", "session_id": "b", "client": "c"}]
        self.assertEqual({r[0] for r in summary.group(ps, "day")}, {"(none)", summary._local_day(ps[0]["started_at"])})
        row = [r for r in summary.group(ps, "session") if r[0].startswith("a")][0]
        self.assertEqual(row[1:], [1, 1000, 50, 0, 0, 1050, 2.0, 2.0])
        self.assertIn("_No prompts._", summary.render_md(summary.build(None, date(2020, 1, 1), date(2020, 1, 2))))
        self.assertEqual(summary.md_table(["a"], [["x|y\nz"], [None]]).splitlines()[2:], ["| x\\|y z |", "|  |"])

    def test_cli_summary_stdout_file_and_auto(self):
        rc, out, _ = self.cli(["summary"])
        self.assertEqual(rc, 0)
        self.assertIn("**2 prompts**", out)
        self.assertEqual(json.loads(self.cli(["summary", "--format", "json", "--days", "2"])[1])["totals"]["prompts"], 2)
        target = self.tmp / "s.md"
        rc, _, err = self.cli(["summary", "-o", str(target)])
        self.assertIn("summary written", err)
        if POSIX:  # Windows has no POSIX modes; ACLs on the profile folder keep files private
            self.assertEqual(os.stat(target).st_mode & 0o777, 0o600)
        self.assertEqual(self.cli(["summary", "--auto", "pdf"])[0], 2)
        out = self.cli(["summary", "--auto", "md, json"])[1]
        self.assertIn("summary.md", out)
        self.assertTrue(os.path.exists(summary.auto_path("json")))
        self.assertIn("automatic summary: off", self.cli(["summary", "--auto", "off"])[1])
        self.assertEqual(summary.refresh_auto(), [])

    def test_auto_refresh_is_throttled_and_hook_triggers_it(self):
        settings.set_summary_formats(["md"])
        self.assertEqual(summary.refresh_auto(), [summary.auto_path("md")])
        self.assertEqual(summary.refresh_auto(), [])  # fresh: skipped
        old = time.time() - summary.AUTO_MIN_INTERVAL_S - 1
        os.utime(summary.auto_path("md"), (old, old))
        with mock.patch.object(claude, "handle_hook"), mock.patch("sys.stdin", io.StringIO(
                json.dumps({"hook_event_name": "Stop"}))):
            hook.run(["claude"])
        self.assertGreater(os.path.getmtime(summary.auto_path("md")), old + 1)
        with mock.patch.object(summary, "refresh_auto") as r, mock.patch.object(copilot, "handle_hook"), \
                mock.patch("sys.stdin", io.StringIO("{}")):
            hook.run(["copilot", "agentStop"])
        r.assert_called_once()

    def test_summary_from_jsonl_store(self):
        write_lines(jsonl_store.records_path(), [{"prompt_id": "j1", "started_at": db.now_iso(), "client": "claude-code",
                                                  "session_id": "s", "input_tokens": 500}])
        with mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_STORE": "jsonl"}):
            s = summary.build(1)
        self.assertEqual((s["store"], s["totals"]["prompts"]), ("jsonl", 1))


class MarkdownExportTests(DataCase):
    def test_export_md_and_tail_ids(self):
        self.prompt("cc:s1:123456789", db.now_iso())
        self.call("cc:s1:123456789", "k", db.now_iso())
        out = self.cli(["export", "--format", "md"])[1]
        self.assertEqual(out.splitlines()[1].count("---|"), len(manage.EXPORT_PROMPT_COLS) + 5)
        self.assertIn("cc:s1:123456789", out)
        with mock.patch.object(report.copilot, "import_all", return_value=0):
            self.assertIn("cc:s1:123456789", self.cli(["tail"])[1])
        target = self.tmp / "e.md"
        self.assertEqual(manage.write_export(["a"], [[1]], "md", str(target)), 1)
        self.assertEqual(target.read_text().splitlines()[-1], "| 1 |")


class WindowsLockTests(DataCase):
    """The msvcrt lock path, driven by a stand-in module so it runs on every OS."""

    def fake_msvcrt(self, fail_times):
        calls = {"lock": 0}

        def locking(fd, mode, n):
            if mode == fake.LK_NBLCK:
                calls["lock"] += 1
                if calls["lock"] <= fail_times:
                    raise OSError("locked")

        fake = mock.Mock(LK_NBLCK=2, LK_UNLCK=0, locking=locking)
        return fake, calls

    def test_waits_then_locks(self):
        fake, calls = self.fake_msvcrt(fail_times=2)
        with mock.patch.object(jsonl_store, "fcntl", None), mock.patch.object(jsonl_store, "msvcrt", fake):
            with jsonl_store._locked():
                pass
        self.assertEqual(calls["lock"], 3)

    def test_gives_up_after_timeout(self):
        fake, _ = self.fake_msvcrt(fail_times=10**9)
        with mock.patch.object(jsonl_store, "fcntl", None), mock.patch.object(jsonl_store, "msvcrt", fake), \
                mock.patch.object(jsonl_store, "LOCK_TIMEOUT_S", 0.1):
            with self.assertRaises(TimeoutError):
                with jsonl_store._locked():
                    self.fail("must not enter the block without the lock")
        with open(db.error_log_path(), encoding="utf-8") as f:
            self.assertIn("jsonl.lock still held", f.read())


class DefaultOffTests(DataCase):
    """1.8.0: a new install records nothing until `promptsuite_telemetry on`; an older install keeps recording."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(settings, "DEFAULT_ENABLED", False)
        patcher.start()
        self.addCleanup(patcher.stop)
        # The fixture's database was created with recording on; start from a config without the key.
        if os.path.exists(settings.config_path()):
            os.remove(settings.config_path())

    def test_other_commands_do_not_turn_recording_on(self):
        self.conn.close()
        os.remove(db.db_path())
        for args in (["stats"], ["tail"], ["off"]):
            with self.subTest(args=args):
                self.assertEqual(self.cli(args)[0], 0)
                self.assertFalse(settings.enabled())  # a database created by a report is not an old install
        self.assertTrue(os.path.exists(db.db_path()))

    def test_new_install_is_off_until_turned_on(self):
        self.conn.close()  # Windows can't delete a file that is still open
        os.remove(db.db_path())
        self.assertFalse(settings.enabled())
        rc, out, _ = self.cli(["init"])
        self.assertIn("Recording is off (the default)", out)
        self.assertEqual(settings.load()["enabled"], False)
        self.assertFalse(settings.enabled())  # the new database does not make it look like an old install
        self.assertFalse(settings.recording_at(db.now_iso()))
        self.assertTrue(settings.set_enabled(True))
        self.assertFalse(settings.recording_at(db.add_seconds(db.now_iso(), -60)))  # before "on": skipped
        self.assertTrue(settings.recording_at(db.add_seconds(db.now_iso(), 60)))
        self.assertNotIn("Recording is off", self.cli(["init"])[1])

    def test_on_without_init_skips_earlier_history(self):
        self.conn.close()
        os.remove(db.db_path())
        self.assertTrue(settings.set_enabled(True))
        self.assertEqual(settings.off_periods()[0][0], settings.EPOCH)
        self.assertFalse(settings.recording_at(db.add_seconds(db.now_iso(), -60)))

    def test_existing_install_keeps_recording(self):
        self.assertTrue(os.path.exists(db.db_path()))
        self.assertTrue(settings.enabled())
        self.assertTrue(settings.mark_new_install())
        self.assertNotIn("enabled", settings.load())
        settings.save({"enabled": False})
        self.assertFalse(settings.enabled())

    def test_log_error_sanitizes_permissions_and_bounds_size(self):
        import stat

        log_path = db.error_log_path()
        db.log_error("one\ntwo\rthree " + ("A" * 1200))
        with open(log_path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("one two three ", lines[0])
        self.assertLessEqual(len(lines[0]), db._LOG_MAX_LINE)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(log_path).st_mode), 0o600)

        with mock.patch.object(db, "_LOG_MAX_BYTES", 200), mock.patch.object(db, "_LOG_KEEP_BYTES", 100):
            for idx in range(10):
                db.log_error(f"entry-{idx:02d}-" + ("x" * 35))
        with open(log_path, "rb") as f:
            trimmed = f.read()
        self.assertLessEqual(len(trimmed), 200)
        self.assertIn(b"entry-09-", trimmed)
        self.assertNotIn(b"entry-00-", trimmed)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(log_path).st_mode), 0o600)

        with mock.patch.object(db, "_LOG_MAX_BYTES", 10), mock.patch(
            "promptsuite_telemetry.db.os.replace", side_effect=OSError("disk full")
        ):
            db.log_error("trigger")
        self.assertEqual([n for n in os.listdir(os.path.dirname(log_path)) if n.startswith(".log-")], [])
