"""Tests for 1.6.0: versioned SQL views, the read-only `sql` command and budgets."""
import io
import json
import os
from datetime import date
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)
from test_manage import DataCase
from test_storage import JsonlCase, write_lines

from promptsuite_telemetry import (
    budget,
    db,
    jsonl_store,
    report,
    settings,
    statusline,
    summary,
)


class ViewTests(DataCase):
    def setUp(self):
        super().setUp()
        self.prompt("p1", db.now_iso())
        self.call("p1", "k1", db.now_iso(), tool="t1")
        self.prompt("cph:x", db.now_iso())  # Copilot hook placeholder: not a real prompt
        self.conn.execute("UPDATE prompts SET status='open' WHERE prompt_id='cph:x'")
        self.prompt("p2", db.now_iso(), session="s2", client="copilot-cli", aiu=1.5)
        self.call("p2", "k2", db.now_iso(), aiu=1.5)

    def test_views_contract(self):
        cols = lambda v: [r[1] for r in self.conn.execute(f"PRAGMA table_info({v})")]  # noqa: E731
        self.assertEqual(set(db.VIEWS), {"v_prompts", "v_llm_calls", "v_tool_calls", "v_daily"})
        self.assertNotIn("prompt_preview", cols("v_prompts"))
        for c in ("prompt_id", "repo", "day", "total_tokens", "ai_units", "feedback_score"):
            self.assertIn(c, cols("v_prompts"))
        self.assertFalse([c for c in cols("v_prompts") if c.startswith("route_")])
        for c in ("ts", "ended_at", "duration_ms"):
            self.assertIn(c, cols("v_tool_calls"))
        self.assertEqual({r[0] for r in self.conn.execute("SELECT prompt_id FROM v_prompts")}, {"p1", "p2"})
        p1 = self.conn.execute("SELECT repo, day, total_tokens FROM v_prompts WHERE prompt_id='p1'").fetchone()
        self.assertEqual(p1, ("repo-a", date.today().isoformat(), 1100))
        self.assertEqual(self.conn.execute("SELECT ai_units, status FROM v_llm_calls WHERE call_key='k2'").fetchone(),
                         (1.5, "unknown"))
        self.assertEqual(self.conn.execute("SELECT name, status, repo FROM v_tool_calls").fetchone(),
                         (None, "ok", "repo-a"))
        daily = {r[0]: r[1:] for r in self.conn.execute("SELECT client, prompts, ai_units FROM v_daily")}
        self.assertEqual(daily["claude-code"][0], 1)
        self.assertEqual(daily["copilot-cli"], (1, 1.5))
        self.assertEqual(self.conn.execute("SELECT value FROM meta WHERE key='views_version'").fetchone()[0], "3")
        self.assertNotIn("cost_usd", cols("v_prompts") + cols("v_llm_calls") + cols("v_daily"))

    def test_views_are_recreated(self):
        self.conn.execute("DROP VIEW v_daily")
        db.init_db(self.conn)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM v_daily").fetchone()[0], 2)

    def test_sql_command(self):
        rc, out, _ = self.cli(["sql", "SELECT prompt_id, client FROM v_prompts ORDER BY prompt_id"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.split()[:4], ["prompt_id", "client", "p1", "claude-code"])
        out = self.cli(["sql", "SELECT prompt_id FROM v_prompts ORDER BY 1", "--format", "json"])[1]
        self.assertEqual(json.loads(out), [{"prompt_id": "p1"}, {"prompt_id": "p2"}])
        self.assertIn("| prompt_id |", self.cli(["sql", "SELECT prompt_id FROM v_prompts", "--format", "md"])[1])
        self.assertEqual(self.cli(["sql", "SELECT 1 AS x", "--format", "csv"])[1].split(), ["x", "1"])

    def test_sql_is_read_only(self):
        for q in ("DELETE FROM prompts", "UPDATE prompts SET input_tokens=0", "DROP VIEW v_daily",
                  f"ATTACH '{self.tmp / 'x.db'}' AS x", "PRAGMA user_version=1", "SELEC nonsense",
                  "SELECT 1; DELETE FROM prompts"):
            with self.subTest(q=q):
                rc, _, err = self.cli(["sql", q])
                self.assertEqual(rc, 2)
                self.assertIn("promptsuite-telemetry sql:", err)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM prompts").fetchone()[0], 3)
        self.assertFalse((self.tmp / "x.db").exists())

    def test_sql_without_database(self):
        self.conn.close()
        os.remove(db.db_path())
        rc, _, err = self.cli(["sql", "SELECT 1"])
        self.assertEqual(rc, 2)
        self.assertIn("no database yet", err)


class BudgetLimitTests(DataCase):
    def test_period_starts(self):
        wed = date(2026, 12, 2)
        self.assertEqual(budget.period_start("daily", wed), db.local_date_start(wed))
        self.assertEqual(budget.period_start("weekly", wed), db.local_date_start(date(2026, 11, 30)))
        self.assertEqual(budget.period_start("monthly", wed), db.local_date_start(date(2026, 12, 1)))

    def test_set_and_clear(self):
        budget.set_limits(daily=5, monthly=100)
        budget.set_limits(weekly=20, repo="repo-a")
        self.assertEqual(settings.load()["budget"], {"daily_tokens": 5, "monthly_tokens": 100})
        budget.set_limits(daily=0)  # 0 removes one limit
        lim, problems = budget.limits()
        self.assertEqual((lim, problems), ({budget.ALL: {"monthly": 100}, "repo-a": {"weekly": 20}}, []))
        budget.set_limits(repo="repo-a", clear=True)
        budget.set_limits(clear=True)
        self.assertEqual(budget.limits(), ({}, []))
        with self.assertRaises(ValueError):
            budget.set_limits(daily=-1)

    def test_repo_file_wins_and_bad_entries_are_reported(self):
        root = self.tmp / "proj"
        (root / ".git").mkdir(parents=True)
        (root / "sub").mkdir()
        (root / budget.REPO_FILE).write_text("[budget]\ndaily_tokens = 2_000_000\nmonthly_tokens = 30_500_000\n")
        budget.set_limits(daily=9, repo="proj")
        lim, problems = budget.limits(str(root / "sub"))
        self.assertEqual((lim["proj"], problems), ({"daily": 2_000_000, "monthly": 30_500_000}, []))
        self.assertIsNone(budget.repo_root(str(self.tmp)))
        self.assertIsNone(budget.repo_root(None))
        for text, msg in (("[budget]\nhourly_tokens = 1\n", "unknown budget key"),
                          ("[budget]\ndaily_usd = 1\n", "no longer supported; budgets are in tokens"),
                          ("[budget]\ndaily_tokens = 0\n", "at least 1"),
                          ("[budget]\ndaily_tokens = true\n", "at least 1"),
                          ("[budget]\ndaily_tokens = 0.5\n", "at least 1"),
                          ("[budget]\ndaily_tokens = inf\n", "at least 1"),
                          ("[budget]\ndaily_tokens = nan\n", "at least 1"),
                          ("budget = 3\n", "must be a table"),
                          ("[budget\n", "promptsuite_telemetry.toml")):
            with self.subTest(text=text):
                (root / budget.REPO_FILE).write_text(text)
                lim, problems = budget.limits(str(root))
                self.assertIn(msg, problems[0])
                self.assertEqual(lim, {"proj": {"daily": 9}})
        settings.save({"budget": {"daily_tokens": "x"}, "repo_budgets": {"r": {"daily_tokens": -1}, "empty": {}}})
        lim, problems = budget.limits()
        self.assertEqual((lim, len(problems)), ({}, 2))
        settings.save({"repo_budgets": ["not", "a", "dict"]})
        self.assertEqual(budget.limits(), ({}, []))

    def test_simple_toml_parser_and_py310_fallback(self):
        parsed = budget._parse_simple_toml(
            '# full line comment\n'
            '\n'
            '[budget] # inline comment\n'
            'daily_tokens = 2_000_000 # trailing\n'
            'flag_on = true\n'
            'flag_off = false\n'
            'ratio = 0.5\n'
            'inf_val = inf\n'
            'quoted = "a # b \\"c\\" \\\\d"\n'
            "literal = 'x # y'\n"
            '[nested.sub]\n'
            'n = -4\n'
        )
        self.assertEqual(parsed["budget"]["daily_tokens"], 2_000_000)
        self.assertIs(parsed["budget"]["flag_on"], True)
        self.assertIs(parsed["budget"]["flag_off"], False)
        self.assertEqual(parsed["budget"]["ratio"], 0.5)
        self.assertEqual(parsed["budget"]["quoted"], 'a # b "c" \\d')
        self.assertEqual(parsed["budget"]["literal"], "x # y")
        self.assertEqual(parsed["nested"]["sub"]["n"], -4)

        for bad in (
            '[budget\n',
            '[[budget]]\n',
            '[]\n',
            'a = 1\n[a.b]\n',
            'no_equals\n',
            'bad!key = 1\n',
            'a = 1\na = 2\n',
            'a = "unterminated\n',
            'a = \n',
            'a = [1, 2]\n',
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                budget._parse_simple_toml(bad)

        root = self.tmp / "proj_py310"
        (root / ".git").mkdir(parents=True)
        (root / budget.REPO_FILE).write_text("[budget]\ndaily_tokens = 123_456\n", encoding="utf-8")
        with mock.patch.object(budget.sys, "version_info", (3, 10, 0)):
            lim, problems = budget.limits(str(root))
        self.assertEqual((lim["proj_py310"], problems), ({"daily": 123_456}, []))


class BudgetStatusTests(DataCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(report.copilot, "import_all", return_value=0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.prompt("p1", db.now_iso())  # repo-a
        self.call("p1", "k1", db.now_iso(), inp=1_000_000)  # 1,000,100 tokens with output
        self.prompt("p2", db.now_iso(), session="s2")
        db.upsert_session(self.conn, "s2", "claude-code", db.now_iso(), repo="repo-b")
        self.call("p2", "k2", db.now_iso(), inp=100_000)
        total = "input_tokens + output_tokens + cache_read_tokens + cache_write_tokens"
        self.spent = self.conn.execute(f"SELECT SUM({total}) FROM prompts").fetchone()[0]
        self.spent_a = self.conn.execute(f"SELECT {total} FROM prompts WHERE prompt_id='p1'").fetchone()[0]
        self.assertEqual((self.spent, self.spent_a), (1_100_200, 1_000_100))

    def test_token_count_argument(self):
        from promptsuite_telemetry import cli
        for text, n in (("2000000", 2_000_000), ("2_000_000", 2_000_000), ("2M", 2_000_000), ("500k", 500_000),
                        ("1.5B", 1_500_000_000), (" 0 ", 0)):
            self.assertEqual(cli._token_count(text), n)
        for bad in ("", "M", "-1", "nan", "inf", "2X"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cli._token_count(bad)
        self.assertEqual(self.cli(["budget", "set", "--weekly", "3M"])[0], 0)
        self.assertEqual(settings.load()["budget"], {"weekly_tokens": 3_000_000})

    def test_states_and_worst(self):
        budget.set_limits(daily=self.spent * 2, monthly=round(self.spent / 0.9))
        budget.set_limits(weekly=self.spent_a // 2, repo="repo-a")
        rows, _ = budget.status(self.conn)
        by = {(r["scope"], r["period"]): r for r in rows}
        self.assertEqual(by[(budget.ALL, "daily")]["state"], "ok")
        self.assertEqual(by[(budget.ALL, "monthly")]["state"], "warn")
        self.assertEqual(by[("repo-a", "weekly")]["state"], "over")
        self.assertEqual(by[("repo-a", "weekly")]["pct"], 200)
        w = budget.worst(rows)
        self.assertEqual(w["scope"], "repo-a")
        self.assertTrue(budget.short(w).startswith("⚠ repo-a weekly 1.0M/500.1K tok"))
        self.assertEqual(budget.short(by[(budget.ALL, "monthly")]), "monthly budget 90%")
        self.assertIsNone(budget.worst([by[(budget.ALL, "daily")]]))
        self.assertEqual(budget.status(self.conn, cfg={}), ([], []))

    def test_cli(self):
        self.assertIn("no budgets set", self.cli(["budget"])[1])
        rc, out, _ = self.cli(["budget", "set", "--daily", "10"])
        self.assertEqual(rc, 0)
        self.assertIn("OVER", out)
        self.assertEqual(self.cli(["budget", "--exit-code"])[0], 1)
        rows = json.loads(self.cli(["budget", "--json"])[1])
        self.assertEqual(rows[0]["state"], "over")
        self.assertEqual(self.cli(["budget", "set"])[0], 2)
        with self.assertRaises(SystemExit):
            self.cli(["budget", "set", "--daily", "-1"])
        settings.save({**settings.load(), "repo_budgets": {"bad": {"x": 1}}})
        self.assertIn("unknown budget key", self.cli(["budget"])[2])
        self.assertIn("cleared for all usage", self.cli(["budget", "clear"])[1])
        self.assertIn("cleared for bad", self.cli(["budget", "clear", "--repo", "bad"])[1])
        self.assertEqual(self.cli(["budget", "--exit-code"])[0], 0)

    def test_doctor_and_summary(self):
        budget.set_limits(daily=10_000_000)
        self.assertIn("1 budgets within limits", self.cli(["doctor"])[1])
        budget.set_limits(daily=10)
        settings.save({**settings.load(), "repo_budgets": {"bad": {"x": 1}}})
        out = self.cli(["doctor"])[1]
        self.assertIn("WARN budget (all) today", out)
        self.assertIn("WARN budget: config.json", out)
        s = summary.build(1)
        self.assertEqual(s["budgets"][0]["state"], "over")
        self.assertIn("## Budgets", summary.render_md(s))

    def test_statusline_segment(self):
        root = self.tmp / "repo-a"
        (root / ".git").mkdir(parents=True)
        (root / budget.REPO_FILE).write_text(f"[budget]\ndaily_tokens = {self.spent_a // 2}\n")

        def run(payload):
            out = io.StringIO()
            statusline.run(io.StringIO(json.dumps(payload)), out)
            return out.getvalue().strip()
        self.assertNotIn("⚠", run({"session_id": "s1"}))
        self.assertIn("· ⚠ repo-a daily 1.0M/500.1K tok", run({"session_id": "s1", "workspace": {"current_dir": str(root)}}))
        self.assertIn("⚠ repo-a", run({"cwd": str(root)}))
        (root / budget.REPO_FILE).write_text("[budget\n")  # broken file: line still shows, no segment
        self.assertTrue(run({"cwd": str(root)}).startswith("PT today"))
        with mock.patch.object(budget, "status", side_effect=RuntimeError):
            self.assertTrue(run({"cwd": str(root)}).startswith("PT today"))


class JsonlBudgetTests(JsonlCase):
    def test_budget_from_records(self):
        write_lines(jsonl_store.records_path(), [
            {"prompt_id": "a", "started_at": db.now_iso(), "repo": "r1", "input_tokens": 3000, "output_tokens": 0},
            {"prompt_id": "b", "started_at": db.now_iso(), "repo": "r2", "input_tokens": 600, "cache_read_tokens": 400},
            {"prompt_id": "c", "started_at": "2020-01-01T00:00:00Z", "repo": "r1", "input_tokens": 50_000}])
        budget.set_limits(daily=5000)
        budget.set_limits(daily=2000, repo="r1")
        rows, _ = budget.status(None)
        self.assertEqual({(r["scope"], r["used"], r["state"]) for r in rows},
                         {(budget.ALL, 4000, "warn"), ("r1", 3000, "over")})
        self.assertIn("OVER", self.cli(["budget"])[1])
        out = io.StringIO()
        statusline.run(io.StringIO("{}"), out)
        self.assertIn("⚠ r1 daily 3.0K/2.0K tok", out.getvalue())
        self.assertEqual(summary.build(1)["budgets"][0]["scope"], budget.ALL)
        self.assertEqual(self.cli(["sql", "SELECT 1"])[0], 2)  # needs SQLite
