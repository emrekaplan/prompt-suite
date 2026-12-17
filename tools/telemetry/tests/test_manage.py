"""Tests for show, export, prune and statusline."""
import contextlib
import csv
import io
import json
import os
import unittest
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)
from support import HomeCase

from promptsuite_telemetry import cli, db, manage, statusline

POSIX = os.name != "nt"


class DataCase(HomeCase):
    HOME_DIR = "data"
    CONNECT = True

    def prompt(self, pid, started, session="s1", client="claude-code", preview="hello", aiu=None):
        db.upsert_session(self.conn, session, client, started, repo="repo-a")
        self.conn.execute(
            "INSERT INTO prompts (prompt_id, session_id, client, started_at, status, prompt_preview, "
            "trace_id) VALUES (?,?,?,?,'done',?,?)",
            (pid, session, client, started, preview,
             f"t-{pid}" if aiu else None))
        if aiu:
            self.conn.execute("INSERT INTO otel_roots (trace_id) VALUES (?)", (f"t-{pid}",))

    def call(self, pid, key, ts, inp=1000, model="claude-sonnet-5-5", aiu=None, tool=None):
        db.upsert_call(self.conn, {"call_key": key, "prompt_id": pid, "client": "claude-code", "model": model,
                                   "ts": ts, "input_tokens": inp, "output_tokens": 100,
                                   "nano_aiu": None if aiu is None else int(aiu * 1e9)})
        if tool:
            self.conn.execute("INSERT INTO tool_calls (call_key, prompt_id, status) VALUES (?,?,?)",
                              (tool, pid, "ok"))
        db.recompute_prompt(self.conn, pid)

    def cli(self, argv, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", io.StringIO(stdin or "")):
            rc = cli.main(argv)
        return rc, out.getvalue(), err.getvalue()


def ago(days):
    return db.add_seconds(db.now_iso(), -days * 86400)


class ShowTests(DataCase):
    def test_detail_by_prefix_with_calls_and_tools(self):
        self.prompt("cc:s1:111", db.now_iso())
        self.call("cc:s1:111", "k1", db.now_iso(), tool="t1")
        self.call("cc:s1:111", "k2", db.now_iso(), model="mystery")
        d = manage.prompt_detail(self.conn, "cc:s1:1")
        self.assertEqual((d["prompt_id"], d["repo"], len(d["calls"]), d["tools"]), ("cc:s1:111", "repo-a", 2, {"ok": 1}))
        self.assertNotIn("cost_usd", d)
        rc, out, _ = self.cli(["show", "cc:s1:111"])
        self.assertEqual(rc, 0)
        for text in ("tokens   in 2,000", "mystery", "preview  hello"):
            self.assertIn(text, out)
        rc, out, _ = self.cli(["show", "cc:s1:111", "--json"])
        self.assertEqual(json.loads(out)["calls"][0]["call_key"], "k1")

    def test_ambiguous_missing_and_wildcard_refs(self):
        self.prompt("cc:a1", db.now_iso())
        self.prompt("cc:a2", db.now_iso())
        for ref, msg in (("cc:a", "more than one"), ("zz", "no prompt matches"), ("cc_%", "no prompt matches")):
            with self.subTest(ref=ref):
                rc, _, err = self.cli(["show", ref])
                self.assertEqual(rc, 2)
                self.assertIn(msg, err)


class ExportTests(DataCase):
    def setUp(self):
        super().setUp()
        self.prompt("new", db.now_iso(), preview="secret-ish")
        self.call("new", "k1", db.now_iso())
        self.prompt("old", ago(10))
        self.call("old", "k2", ago(10))
        self.prompt("cph:x", db.now_iso())
        self.conn.execute("UPDATE prompts SET status='open' WHERE prompt_id='cph:x'")

    def test_csv_prompts_window_and_preview_opt_in(self):
        rc, out, _ = self.cli(["export", "--days", "1"])
        rows = list(csv.DictReader(io.StringIO(out)))
        self.assertEqual([r["prompt_id"] for r in rows], ["new"])
        self.assertNotIn("prompt_preview", rows[0])
        self.assertEqual(rows[0]["repo"], "repo-a")
        out = self.cli(["export", "--include-preview"])[1]
        rows = list(csv.DictReader(io.StringIO(out)))
        self.assertEqual({r["prompt_id"] for r in rows}, {"new", "old"})  # placeholder rows excluded
        self.assertIn("secret-ish", out)

    def test_json_calls_to_private_file(self):
        path = self.tmp / "calls.json"
        rc, _, err = self.cli(["export", "--table", "calls", "--format", "json", "-o", str(path)])
        self.assertIn("exported 2 rows", err)
        data = json.loads(path.read_text())
        self.assertEqual({d["call_key"] for d in data}, {"k1", "k2"})
        if POSIX:  # Windows has no POSIX modes; ACLs on the profile folder keep files private
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            manage.export_rows(self.conn, table="nope")
        with self.assertRaises(ValueError):
            manage.export(self.conn, fmt="xml")

    def test_csv_formula_neutralization_preserves_numbers_and_json_md(self):
        rows = [["=CMD()", "+1", "-2", "@SUM(1)", "\tcmd", "\rcmd", 42, -5, "safe"]]
        cols = ["a", "b", "c", "d", "e", "f", "g", "h", "i"]
        csv_buf = io.StringIO()
        with contextlib.redirect_stdout(csv_buf):
            manage.write_export(cols, rows, fmt="csv")
        csv_lines = [line for line in csv_buf.getvalue().split("\n") if line]
        parsed = next(csv.reader([csv_lines[1]]))
        self.assertEqual(parsed, ["'=CMD()", "'+1", "'-2", "'@SUM(1)", "'\tcmd", "'\rcmd", "42", "-5", "safe"])

        for fmt in ("json", "md"):
            other_buf = io.StringIO()
            with contextlib.redirect_stdout(other_buf):
                manage.write_export(cols[:1], [["=CMD()"]], fmt=fmt)
            self.assertNotIn("'=CMD()", other_buf.getvalue())
            self.assertIn("=CMD()", other_buf.getvalue())


class PruneTests(DataCase):
    def setUp(self):
        super().setUp()
        self.prompt("old", ago(40), session="s-old")
        self.call("old", "k-old", ago(40), tool="t-old")
        self.prompt("old-cp", ago(40), session="s-old", client="copilot-cli", aiu=1.0)
        self.prompt("mixed-old", ago(40), session="s-mixed")
        self.prompt("mixed-new", db.now_iso(), session="s-mixed")
        self.call("mixed-new", "k-new", db.now_iso())

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_dry_run_changes_nothing(self):
        rc, out, _ = self.cli(["prune", "--older-than", "30"])
        self.assertIn("would delete 3 prompts, 1 llm_calls, 1 tool_calls, 1 sessions", out)
        self.assertEqual(self.count("prompts"), 4)

    def test_explicit_dry_run_changes_nothing_and_excludes_yes(self):
        rc, out, _ = self.cli(["prune", "--older-than", "30", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("would delete 3 prompts", out)
        self.assertEqual(self.count("prompts"), 4)
        with self.assertRaises(SystemExit):
            self.cli(["prune", "--older-than", "30", "--dry-run", "--yes"])
        self.assertEqual(self.count("prompts"), 4)

    def test_apply_deletes_old_rows_and_orphan_sessions_only(self):
        rc, out, _ = self.cli(["prune", "--older-than", "30", "--yes", "--vacuum"])
        self.assertEqual(rc, 0)
        self.assertIn("deleted 3 prompts", out)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT prompt_id FROM prompts")], ["mixed-new"])
        self.assertEqual([r[0] for r in self.conn.execute("SELECT session_id FROM sessions")], ["s-mixed"])
        self.assertEqual((self.count("llm_calls"), self.count("tool_calls"), self.count("otel_roots")), (1, 0, 0))
        with self.assertRaises(ValueError):
            manage.prune(self.conn, 0)


class StatuslineTests(DataCase):
    def test_line_with_session_and_copilot_units(self):
        self.prompt("a", db.now_iso(), session="s1")
        self.call("a", "k1", db.now_iso(), inp=1_000_000)          # 1,000,000 in + 100 out
        self.prompt("b", db.now_iso(), session="cp", client="copilot-cli", aiu=2.5)
        self.call("b", "k2", db.now_iso(), model="mystery", aiu=2.5)
        self.prompt("y", ago(3), session="s1")
        self.call("y", "k3", ago(3), inp=1_000_000)
        rc, out, _ = self.cli(["statusline"], stdin=json.dumps({"session_id": "s1", "cost": {}}))
        self.assertEqual(rc, 0)
        # today: 1,000,100 (a) + 1,100 (b); session s1: a + y (3 days ago)
        self.assertEqual(out, "PT today 1.0M tok + 2.5 AIU · session 2.0M tok\n")

    def test_never_fails(self):
        for stdin in ("", "not json", "[]", json.dumps({"session_id": 5})):
            with self.subTest(stdin=stdin):
                rc, out, err = self.cli(["statusline"], stdin=stdin)
                self.assertEqual((rc, err), (0, ""))
                self.assertTrue(out.startswith("PT today 0 tok"))
        with mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_HOME": str(self.tmp / "none")}):
            self.assertEqual(self.cli(["statusline"], stdin="{}")[1], "\n")
        buf = io.StringIO()
        with mock.patch.object(statusline, "line", side_effect=RuntimeError("boom")):
            self.assertEqual(statusline.run(io.StringIO("{}"), buf), 0)
        self.assertEqual(buf.getvalue(), "\n")


if __name__ == "__main__":
    unittest.main()
