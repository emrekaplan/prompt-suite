"""Tests for 1.4.0: feedback, stats --by session, --since/--until, tools, price overrides."""
import json
import os
import sqlite3
from datetime import date, timedelta
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)
from test_manage import DataCase, ago

from prompt_telemetry import claude, copilot, db, prices, report


class FeedbackTests(DataCase):
    def setUp(self):
        super().setUp()
        self.prompt("cc:s1:111", ago(1))
        self.prompt("cp:abc", db.now_iso(), session="cp", client="copilot-cli")

    def score(self, pid):
        return self.conn.execute("SELECT feedback_score, feedback_note FROM prompts WHERE prompt_id=?",
                                 (pid,)).fetchone()

    def test_rate_by_prefix_last_and_clear(self):
        rc, out, _ = self.cli(["feedback", "cc:s1:1", "4", "--note", "good diff"])
        self.assertEqual((rc, out.strip()), (0, "rated cc:s1:111: 4/5"))
        self.assertEqual(self.score("cc:s1:111"), (4, "good diff"))
        self.cli(["feedback", "last", "2"])
        self.assertEqual(self.score("cp:abc"), (2, None))
        self.cli(["feedback", "last", "5", "--client", "claude-code"])
        self.assertEqual(self.score("cc:s1:111")[0], 5)
        rc, out, _ = self.cli(["feedback", "cp:abc", "--clear"])
        self.assertEqual((rc, self.score("cp:abc")), (0, (None, None)))

    def test_errors(self):
        for argv, msg in ((["feedback", "zz", "3"], "no prompt matches"),
                          (["feedback", "cp:abc"], "give a score"),
                          (["feedback", "cp:abc", "3", "--clear"], "give a score"),
                          (["feedback", "cp:abc", "3", "--note", "x" * 1001], "at most 1000")):
            with self.subTest(argv=argv[1:3]):
                rc, _, err = self.cli(argv)
                self.assertEqual(rc, 2)
                self.assertIn(msg, err)
        with self.assertRaises(SystemExit):  # argparse rejects scores outside 1-5
            self.cli(["feedback", "cp:abc", "6"])
        self.conn.execute("DELETE FROM prompts")
        self.assertIn("no prompts recorded", self.cli(["feedback", "last", "3"])[2])


class WindowAndSessionTests(DataCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(report.copilot, "import_all", return_value=0)  # no Copilot files here
        patcher.start()
        self.addCleanup(patcher.stop)
        today = date.today()
        self.days = {n: db.add_seconds(db.local_date_start(today - timedelta(days=n)), 3600) for n in (0, 2, 5)}
        for n, ts in self.days.items():
            self.prompt(f"p{n}", ts, session=f"s{n}")
            self.call(f"p{n}", f"k{n}", ts)

    def test_window_bounds_are_inclusive_local_dates(self):
        d = date.today()
        start, end = db.window(7, d - timedelta(days=2), d - timedelta(days=2))
        self.assertTrue(start <= self.days[2] < end)
        self.assertTrue(self.days[0] >= end and self.days[5] < start)
        self.assertEqual(db.window(None), (None, None))
        self.assertEqual(db.window(3)[1], None)
        with self.assertRaises(ValueError):
            db.window(None, d, d - timedelta(days=1))

    def test_stats_by_session_with_since_until(self):
        d = date.today()
        rc, out, _ = self.cli(["stats", "--by", "session", "--since", str(d - timedelta(days=5)),
                               "--until", str(d - timedelta(days=2))])
        self.assertEqual(rc, 0)
        lines = [ln for ln in out.splitlines() if ln.startswith("s") and not ln.startswith("session")]
        self.assertEqual([ln.split()[0] for ln in lines], ["s2", "s5"])  # newest session first
        self.assertIn("(repo-a)", lines[0])

    def test_reversed_range_and_bad_date_are_usage_errors(self):
        for argv in (["stats", "--since", "2026-12-02", "--until", "2026-12-01"], ["stats", "--since", "Monday"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                self.cli(argv)

    def test_export_since(self):
        out = self.cli(["export", "--since", str(date.today() - timedelta(days=2))])[1]
        self.assertEqual({ln.split(",")[0] for ln in out.splitlines()[1:]}, {"p0", "p2"})


class ToolNameTests(DataCase):
    def test_claude_and_copilot_tool_names(self):
        self.prompt("p1", db.now_iso())
        tp = self.tmp / "t.jsonl"
        entry = {"type": "assistant", "sessionId": "s1", "requestId": "r1", "timestamp": db.now_iso(),
                 "message": {"id": "m1", "model": "claude-sonnet-5-5",
                             "content": [{"type": "tool_use", "id": "tu1", "name": "Bash"},
                                         {"type": "tool_use", "id": "tu2", "name": "Read"}],
                             "usage": {"input_tokens": 10, "output_tokens": 5}}}
        result = {"type": "user", "sessionId": "s1", "timestamp": db.now_iso(),
                  "message": {"content": [{"type": "tool_result", "tool_use_id": "tu1", "is_error": True}]}}
        tp.write_text(json.dumps(entry) + "\n" + json.dumps(result) + "\n")
        claude.ingest_transcript(self.conn, str(tp), forced_prompt="p1", forced_session="s1")
        span = {"traceId": "c" * 32, "spanId": "t1", "parentSpanId": "r", "name": "execute_tool",
                "startTimeUnixNano": "1", "endTimeUnixNano": "2",
                "attributes": [{"key": "gen_ai.operation.name", "value": {"stringValue": "execute_tool"}},
                               {"key": "gen_ai.tool.name", "value": {"stringValue": "Bash"}}]}
        f = self.tmp / "copilot-cli.jsonl"
        f.write_text(json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]}) + "\n")
        copilot.import_all(self.conn, [str(f)])
        self.conn.execute("UPDATE prompts SET started_at=?", (db.now_iso(),))
        rows = {(r[0], r[1]): r[2:] for r in report.tool_rows(self.conn, days=1)}
        self.assertEqual(rows[("Bash", "claude-code")], (1, 1, 0, 100.0, 1))
        self.assertEqual(rows[("Read", "claude-code")][:3], (1, 0, 1))
        self.assertIsNone(rows[("Read", "claude-code")][3])  # outcome unknown: no failure rate
        self.assertEqual(rows[("Bash", "copilot-cli")][:2], (1, 0))
        rc, out, _ = self.cli(["tools", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(json.loads(out)), 3)
        self.conn.execute("INSERT INTO tool_calls (call_key, prompt_id) VALUES ('old', 'p1')")
        self.assertIn("(unnamed)", self.cli(["tools"])[1])

    def test_old_rows_upgrade_to_schema_6(self):
        path = self.tmp / "old.db"
        conn = sqlite3.connect(path, isolation_level=None)
        conn.execute("CREATE TABLE tool_calls (call_key TEXT PRIMARY KEY, prompt_id TEXT NOT NULL)")
        conn.execute("INSERT INTO tool_calls VALUES ('x', 'p')")
        db.init_db(conn)
        self.assertEqual(conn.execute("SELECT name, status FROM tool_calls").fetchone(), (None, "unknown"))
        conn.close()


class PriceOverrideTests(DataCase):
    def write_override(self, text):
        path = prices.override_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def reconnect(self):
        self.conn.close()
        self.conn = db.connect()
        self.addCleanup(self.conn.close)

    def test_override_wins_reprices_and_can_be_removed(self):
        self.prompt("p", db.now_iso())
        self.call("p", "k", db.now_iso(), inp=1_000_000, model="my-local-model")
        self.assertIsNone(self.conn.execute("SELECT cost_usd FROM llm_calls").fetchone()[0])
        header = "model_prefix,effective_from,min_prompt_tokens,in_per_m,out_per_m," \
                 "cache_write_5m_per_m,cache_write_1h_per_m,cache_read_per_m\n"
        self.write_override(header + "my-local-model,2020-01-01,0,1,2,0,0,0\n"
                            "claude-sonnet-5-5,2026-01-01,0,9,10,2.5,4,0.1\n")
        self.reconnect()
        self.assertAlmostEqual(self.conn.execute("SELECT cost_usd FROM llm_calls").fetchone()[0], 1.0002)
        self.assertEqual(prices.lookup(self.conn, "claude-sonnet-5-5", db.now_iso())[4], 9)
        rc, out, _ = self.cli(["prices", "claude-sonnet-5-5"])
        self.assertIn("in 9.0", out)
        self.assertIn("prices.override.csv", self.cli(["prices"])[1])
        os.remove(prices.override_path())
        self.reconnect()
        self.assertEqual(prices.lookup(self.conn, "claude-sonnet-5-5", db.now_iso())[4], 2)
        self.assertIsNone(prices.lookup(self.conn, "my-local-model", db.now_iso()))
        self.assertIn("(none)", self.cli(["prices"])[1])
        self.assertIn("no price", self.cli(["prices", "nope"])[1])

    def test_broken_override_is_logged_and_ignored(self):
        self.write_override("model_prefix,effective_from\nclaude-x,2026-01-01\n")
        with mock.patch.object(db, "log_error") as log:
            self.reconnect()
        self.assertIn("prices.override.csv", log.call_args[0][0])
        self.assertEqual(prices.lookup(self.conn, "claude-sonnet-5-5", db.now_iso())[4], 2)
