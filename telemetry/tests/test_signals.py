"""Tests for 1.7.0: StopFailure, dashboard time series and signals, status line alerts."""
import io
import json
import os
from datetime import date, timedelta
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)
from test_manage import DataCase, ago
from test_storage import JsonlCase, assistant, write_lines

from prompt_telemetry import (
    claude,
    dashboard,
    db,
    hook,
    jsonl_store,
    manage,
    statusline,
    summary,
)


def fire(payload):
    with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
        return hook.run(["claude"])


class StopFailureTests(DataCase):
    def setUp(self):
        super().setUp()
        self.tp = self.tmp / "t.jsonl"
        self.tp.write_text("")
        self.base = {"session_id": "s1", "transcript_path": str(self.tp), "cwd": str(self.tmp)}

    def test_failed_turn_is_recorded_with_error_type(self):
        fire({**self.base, "hook_event_name": "UserPromptSubmit", "prompt": "hi"})
        write_lines(self.tp, [assistant(db.now_iso(), "m1")])
        fire({**self.base, "hook_event_name": "StopFailure", "error": "rate_limit",
              "error_details": "429 Too Many Requests", "last_assistant_message": "API Error: secret text"})
        row = self.conn.execute("SELECT status, error_type, llm_call_count, ended_at FROM prompts").fetchone()
        self.assertEqual(row[:3], ("error", "rate_limit", 1))
        self.assertIsNotNone(row[3])
        dump = "\n".join(str(r) for r in self.conn.execute("SELECT * FROM prompts"))
        self.assertNotIn("429", dump)  # details and message text are never stored
        self.assertNotIn("secret", dump)
        self.assertEqual(self.conn.execute("SELECT error_type FROM v_prompts").fetchone()[0], "rate_limit")
        self.assertEqual(self.conn.execute("SELECT failed_prompts FROM v_daily").fetchone()[0], 1)
        pid = self.conn.execute("SELECT prompt_id FROM prompts").fetchone()[0]
        self.assertIn("error    rate_limit", manage.format_detail(manage.prompt_detail(self.conn, pid)))

    def test_unknown_error_values_are_normalised(self):
        for value in ("rate_limit", "server_error", "something-new", None, 42):
            with self.subTest(value=value):
                self.assertEqual(claude.error_type(value), value if value in claude.ERROR_TYPES else "unknown")

    def test_hook_config_lists_stop_failure(self):
        from prompt_telemetry import cli
        self.assertTrue(cli.CLAUDE_HOOKS["hooks"]["StopFailure"][0]["hooks"][0]["async"])

    def test_export_and_schema_upgrade(self):
        self.prompt("p1", db.now_iso())
        self.conn.execute("UPDATE prompts SET status='error', error_type='server_error'")
        header = self.cli(["export"])[1].splitlines()[0].split(",")
        self.assertIn("error_type", header)
        for v in reversed(db.VIEWS):
            self.conn.execute(f"DROP VIEW {v}")
        self.conn.execute("ALTER TABLE prompts DROP COLUMN error_type")
        self.conn.execute("PRAGMA user_version=7")
        self.assertTrue(db._needs_init(self.conn))
        db.init_db(self.conn)
        self.assertEqual(self.conn.execute("SELECT error_type FROM prompts").fetchone()[0], None)


class JsonlStopFailureTests(JsonlCase):
    def test_failed_turn_and_import(self):
        self.fire("UserPromptSubmit", prompt="x")
        write_lines(self.tp, [assistant(db.now_iso(), "m1")], "a")
        self.fire("StopFailure", error="billing_error")
        rec = jsonl_store.read_records()[0]
        self.assertEqual((rec["status"], rec["error_type"], rec["llm_call_count"]), ("error", "billing_error", 1))
        self.fire("StopFailure")  # nothing open: ignored
        out = io.StringIO()
        statusline.run(io.StringIO(json.dumps({"session_id": "s1"})), out)
        self.assertIn("last turn failed: billing_error", out.getvalue())
        self.assertEqual(summary.build(1)["totals"]["failed_prompts"], 1)
        os.environ.pop("PROMPT_TELEMETRY_STORE")
        self.cli(["import", "jsonl"])
        self.assertEqual(self.conn.execute("SELECT status, error_type FROM prompts").fetchone(),
                         ("error", "billing_error"))


class DashboardTests(DataCase):
    def setUp(self):
        super().setUp()
        today = date.today()
        for n in (0, 1, 3):
            ts = db.add_seconds(db.local_date_start(today - timedelta(days=n)), 3600)
            self.prompt(f"p{n}", ts, session=f"s{n}")
            db.upsert_call(self.conn, {"call_key": f"k{n}", "prompt_id": f"p{n}", "client": "claude-code",
                                       "model": "claude-sonnet-5-5", "ts": ts, "input_tokens": 1000,
                                       "output_tokens": 100, "cache_read_tokens": 3000 * n, "cache_write_tokens": 0})
            self.conn.execute("INSERT INTO tool_calls (call_key, prompt_id, status, name) VALUES (?,?,?,?)",
                              (f"t{n}", f"p{n}", "error" if n == 1 else "ok", "Bash"))
            db.recompute_prompt(self.conn, f"p{n}")
        self.conn.execute("UPDATE prompts SET status='error', error_type='rate_limit' WHERE prompt_id='p1'")

    def test_render_has_time_series_and_signals(self):
        html = dashboard._render(self.conn, 7, db.now_iso())
        for text in ("Daily spend (API-equivalent USD)", "Daily cache hit ratio (%)", "Cost per tool",
                     "Cache waste (top 5)", "Anomaly alerts", "Failed turns by error type", "rate_limit",
                     "<svg class=\"chart\"", "Est. cache waste"):
            self.assertIn(text, html)
        self.assertEqual(html.count('<path d="M'), 3 + 2)  # 3 spend columns, 2 non-zero cache-hit columns
        self.assertIn(f"<title>{date.today().isoformat()}: $", html)
        # cache reads / all input tokens: (0 + 3000 + 9000) / (1000 + 4000 + 10000)
        self.assertIn("80%</div>", html)
        self.assertIn(": $0.0030</title>", html)  # small amounts keep 4 decimals
        self.assertIn("<td>Bash</td><td>3</td><td>1</td><td>33.3%</td><td>3</td>", html)

    def test_columns_helper(self):
        self.assertIn("No telemetry", dashboard._columns([], str, "t"))
        self.assertIn("No telemetry", dashboard._columns([("2026-12-01", 0.0)], str, "t"))
        svg = dashboard._columns([("2026-12-01", 50.0), ("2026-12-02", 0.0)], lambda v: f"{v:.0f}%", "t", scale=100)
        self.assertEqual(svg.count("<path"), 1)
        self.assertIn(">50%</text>", svg)
        self.assertIn('V93.0', svg)  # 50% of a 134px plot drawn from y=22: top at 89 + 4px rounding
        many = dashboard._columns([(f"2026-11-{d:02d}", float(d)) for d in range(1, 31)], str, "t")
        self.assertEqual(many.count('class="tick"'), 6)  # date labels thinned to about 7


class StatuslineSignalTests(DataCase):
    def run_line(self, payload=None):
        out = io.StringIO()
        statusline.run(io.StringIO(json.dumps(payload or {})), out)
        return out.getvalue().strip()

    def test_alerts_today_and_failed_last_turn(self):
        for i in range(25):  # baseline: 5 days ago
            self.prompt(f"b{i}", ago(5 + i / 1000), session="base")
            self.conn.execute("UPDATE prompts SET cost_usd=0.1 WHERE prompt_id=?", (f"b{i}",))
        self.assertNotIn("alert", self.run_line())
        self.prompt("big", db.now_iso(), session="s9")
        self.conn.execute("UPDATE prompts SET cost_usd=5, status='error', error_type='server_error' "
                          "WHERE prompt_id='big'")
        line = self.run_line({"session_id": "s9"})
        self.assertIn("⚠ 1 alert", line)
        self.assertNotIn("alerts", line)
        self.assertTrue(line.endswith("last turn failed: server_error"))
        self.prompt("big2", db.now_iso(), session="s9")
        self.conn.execute("UPDATE prompts SET cost_usd=6 WHERE prompt_id='big2'")
        line = self.run_line({"session_id": "s9"})
        self.assertIn("⚠ 2 alerts", line)
        self.assertNotIn("failed", line)

    def test_summary_counts_failed_turns(self):
        self.prompt("p", db.now_iso())
        self.conn.execute("UPDATE prompts SET status='error'")
        s = summary.build(1)
        self.assertEqual(s["totals"]["failed_prompts"], 1)
        self.assertIn("1 failed turns", summary.render_md(s))


class RoutingBaselineTests(DataCase):
    def test_default_config_and_override(self):
        from prompt_telemetry import insights, settings
        self.assertEqual(insights.baseline_model({}), "claude-opus-5-5")
        self.assertEqual(insights.baseline_model({"routing_baseline": " "}), "claude-opus-5-5")
        self.assertEqual(insights.routing_savings(self.conn, 7)["baseline_model"], "claude-opus-5-5")
        self.assertIn("claude-sonnet-5-5", self.cli(["routing", "--set-baseline", "claude-sonnet-5-5"])[1])
        self.assertEqual(settings.load()["routing_baseline"], "claude-sonnet-5-5")
        self.assertEqual(insights.routing_savings(self.conn, 7)["baseline_model"], "claude-sonnet-5-5")
        self.assertEqual(insights.routing_savings(self.conn, 7, "claude-haiku-5-5")["baseline_model"],
                         "claude-haiku-5-5")
        with self.assertRaises(ValueError):
            insights.set_baseline_model(self.conn, "no-such-model")
        self.assertEqual(self.cli(["routing", "--set-baseline", "no-such-model"])[0], 2)
        self.cli(["routing", "--set-baseline", ""])
        self.assertNotIn("routing_baseline", settings.load())

    def test_route_line_accepts_any_effort_word_and_alias_names(self):
        self.assertEqual(claude.parse_route("↳ balanced → eco · Haiku · low · rename · saved ~-100% in / ~40% out "
                                            "tokens (est.)"), ("balanced", "eco", "low", 0))
        self.assertEqual(claude.parse_route("↳ smart → smart · Opus 6 · ultra · design"),
                         ("smart", "smart", "ultra", 0))
        self.assertIsNone(claude.parse_route("↳ smart → smart · Opus · High · design"))
