import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)

from prompt_telemetry import cli, db, insights
from prompt_telemetry.mcp_server import call_tool


def iso_ago(seconds):
    return db.add_seconds(db.now_iso(), -seconds)


class InsightTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", isolation_level=None)
        db.init_db(self.conn)
        db.upsert_session(self.conn, "s1", "claude-code", repo="repo-a")
        self.addCleanup(self.conn.close)

    def prompt(self, pid, started, session="s1", client="claude-code"):
        db.upsert_session(self.conn, session, client)
        self.conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at) "
                          "VALUES (?,?,?,?)", (pid, session, client, started))

    def call(self, pid, key, ts, cr=0, cw=0, inp=100, out=10, sub=0, cw1h=0, model="claude-opus-5"):
        db.upsert_call(self.conn, {"call_key": key, "prompt_id": pid, "client": "claude-code",
                                   "model": model, "ts": ts, "is_subagent": sub, "input_tokens": inp,
                                   "output_tokens": out, "cache_read_tokens": cr, "cache_write_tokens": cw,
                                   "cache_write_1h_tokens": cw1h})
        db.recompute_prompt(self.conn, pid)


class WasteTests(InsightTestCase):
    def test_rebuild_after_idle_gap_is_flagged_in_tokens(self):
        self.prompt("p1", iso_ago(4000))
        self.call("p1", "a", iso_ago(4000), cr=0, cw=60_000)            # first call: necessarily cold
        self.call("p1", "b", iso_ago(3900), cr=60_000, cw=1_000)        # healthy turn
        self.prompt("p2", iso_ago(3000))
        self.call("p2", "c", iso_ago(3000), cr=2_000, cw=50_000)        # 15 min later: rebuilt
        out = insights.find_waste(self.conn, days=1)
        self.assertEqual([f["prompt_id"] for f in out["findings"]], ["p2"])
        f = out["findings"][0]
        self.assertEqual(f["signals"], ["cache_rebuild"])
        self.assertEqual((f["rebuilds"], f["rebuilt_tokens"], f["rebuilds_after_idle"]), (1, 50_000, 1))
        self.assertEqual(f["rebuilt_while_cache_live_tokens"], 0)  # after the 5-minute cache expired
        self.assertEqual((out["rebuilt_tokens"], out["rebuilt_while_cache_live_tokens"]), (50_000, 0))
        self.assertEqual(f["total_tokens"], 2_000 + 50_000 + 100 + 10)
        self.assertNotIn("est_waste_usd", f)

    def test_rebuild_inside_cache_lifetime_is_reported_separately(self):
        self.prompt("p1", iso_ago(2000))
        self.call("p1", "a", iso_ago(2000), cr=0, cw=60_000)
        self.call("p1", "b", iso_ago(1990), cr=0, cw=60_000)            # 10 s later, cache lost
        f = insights.find_waste(self.conn, days=1)["findings"][0]
        self.assertEqual((f["rebuilds"], f["rebuilds_while_cache_live"], f["rebuilds_after_idle"]), (1, 1, 0))
        self.assertEqual(f["rebuilt_while_cache_live_tokens"], 60_000)

    def test_one_hour_cache_session_counts_a_17_minute_gap_as_live(self):
        self.prompt("p1", iso_ago(2000))
        self.call("p1", "a", iso_ago(2000), cw=60_000)
        self.call("p1", "b", iso_ago(1000), cw=40_000, cw1h=40_000)
        f = insights.find_waste(self.conn, days=1)["findings"][0]
        self.assertEqual((f["rebuilt_tokens"], f["rebuilt_while_cache_live_tokens"]), (40_000, 40_000))

    def test_normal_turns_small_writes_and_subagents_are_ignored(self):
        self.prompt("p1", iso_ago(2000))
        self.call("p1", "a", iso_ago(2000), cw=60_000)
        self.call("p1", "b", iso_ago(1900), cr=200_000, cw=30_000)      # reads dominate
        self.call("p1", "c", iso_ago(1800), cr=0, cw=5_000)             # below the size floor
        self.call("p1", "d", iso_ago(1700), cr=0, cw=80_000, sub=1)     # subagents keep their own cache
        self.assertEqual(insights.find_waste(self.conn, days=1)["findings"], [])

    def test_repeated_rebuilds_and_write_heavy_prompts(self):
        self.prompt("p1", iso_ago(5000))
        for i, secs in enumerate((5000, 4000, 3000, 2000)):
            self.call("p1", f"k{i}", iso_ago(secs), cr=0, cw=30_000)
        out = insights.find_waste(self.conn, days=1)
        f = out["findings"][0]
        self.assertEqual(f["rebuilds"], 3)
        self.assertEqual(sorted(f["signals"]), ["cache_rebuild", "write_heavy"])
        self.assertEqual(out["sessions_with_repeated_rebuilds"], 1)

    def test_window_and_pending_hook_rows(self):
        self.prompt("old", iso_ago(40 * 86400))
        self.call("old", "a", iso_ago(40 * 86400), cw=60_000)
        self.call("old", "b", iso_ago(40 * 86400 - 900), cw=60_000)
        self.assertEqual(insights.find_waste(self.conn, days=7)["findings"], [])
        self.assertEqual(len(insights.find_waste(self.conn, days=60)["findings"]), 1)

    def test_any_model_reports_tokens(self):
        self.prompt("p1", iso_ago(2000))
        self.call("p1", "a", iso_ago(2000), cw=60_000, model="mystery")
        self.call("p1", "b", iso_ago(1000), cw=60_000, model="mystery")
        f = insights.find_waste(self.conn, days=1)["findings"][0]
        self.assertEqual(f["rebuilt_tokens"], 60_000)


class AnomalyTests(InsightTestCase):
    # `size` is in units of 10M tokens, so the ratios of the old cost-based tests still hold.
    def seed_baseline(self, n=25, client="claude-code", size=0.10, tools=4):
        for i in range(n):
            pid = f"b{client}{i}"
            self.prompt(pid, iso_ago(5 * 86400 + i * 60), client=client, session=f"bs{client}")
            self.conn.execute("UPDATE prompts SET input_tokens=?, tool_call_count=?, llm_call_count=? "
                              "WHERE prompt_id=?", (int(size * 1e7), tools, tools, pid))

    def recent(self, pid, size, tools=3, client="claude-code"):
        self.prompt(pid, iso_ago(600), client=client, session=f"rs{client}")
        self.conn.execute("UPDATE prompts SET input_tokens=?, tool_call_count=?, llm_call_count=? "
                          "WHERE prompt_id=?", (int(size * 1e7), tools, tools, pid))

    def alerts(self, **kw):
        return insights.find_anomalies(self.conn, **kw)

    def test_token_outlier_is_flagged_and_normal_prompt_is_not(self):
        self.seed_baseline()
        self.recent("big", size=1.50)
        self.recent("ok", size=0.20)
        out = self.alerts()
        self.assertEqual([(a["prompt_id"], a["metric"]) for a in out["alerts"]], [("big", "total_tokens")])
        self.assertAlmostEqual(out["alerts"][0]["ratio"], 15.0)
        self.assertEqual(out["alerts"][0]["repo"], "(unknown)")

    def test_tool_call_runaway_is_flagged(self):
        self.seed_baseline()
        self.recent("loop", size=0.10, tools=120)
        metrics = {a["metric"] for a in self.alerts()["alerts"]}
        self.assertEqual(metrics, {"tool_call_count", "llm_call_count"})

    def test_floor_suppresses_noise_on_tiny_baselines(self):
        self.seed_baseline(size=0.001, tools=1)
        self.recent("small", size=0.05, tools=10)   # 50x the baseline but below every floor
        self.assertEqual(self.alerts()["alerts"], [])

    def test_too_little_history_skips_instead_of_guessing(self):
        self.seed_baseline(n=5)
        self.recent("big", size=5.0)
        out = self.alerts()
        self.assertEqual(out["alerts"], [])
        self.assertIn("claude-code:total_tokens", out["insufficient_baseline"])

    def test_baselines_are_per_client_and_exclude_the_window(self):
        self.seed_baseline(client="claude-code", size=0.10)
        self.seed_baseline(client="copilot-cli", size=2.00)
        self.recent("cc", size=1.00, client="claude-code")      # 10x its own baseline
        self.recent("cp", size=1.00, client="copilot-cli")      # below its own baseline
        self.assertEqual([a["prompt_id"] for a in self.alerts()["alerts"]], ["cc"])
        # a spike inside the window must not raise its own baseline
        self.recent("spike2", size=1.00)
        self.assertEqual({a["prompt_id"] for a in self.alerts()["alerts"]}, {"cc", "spike2"})

    def test_factor_controls_sensitivity(self):
        self.seed_baseline()
        self.recent("mid", size=0.40)                            # 4x
        self.assertEqual(len(self.alerts(factor=3.0)["alerts"]), 1)
        self.assertEqual(len(self.alerts(factor=5.0)["alerts"]), 0)

    def test_percentile_matches_nearest_rank(self):
        self.assertEqual(insights.percentile(list(range(1, 101)), 0.95), 95)
        self.assertIsNone(insights.percentile([], 0.95))


class SurfaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"PROMPT_TELEMETRY_HOME": str(Path(tmp.name) / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("COPILOT_OTEL_FILE_EXPORTER_PATH", None)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(list(argv))
        return rc, out.getvalue()

    def test_cli_waste_and_alerts_on_an_empty_database(self):
        rc, out = self.run_cli("waste")
        self.assertEqual(rc, 0)
        self.assertIn("0 flagged prompts", out)
        rc, out = self.run_cli("alerts", "--exit-code")
        self.assertEqual((rc, "No anomalies" in out), (0, True))
        rc, out = self.run_cli("alerts", "--json")
        self.assertEqual(json.loads(out)["alerts"], [])

    def test_cli_exit_code_signals_alerts(self):
        conn = db.connect()
        db.upsert_session(conn, "s", "claude-code")
        for i in range(25):
            conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, input_tokens) "
                         "VALUES (?, 's', 'claude-code', ?, 100000)", (f"b{i}", iso_ago(3 * 86400 + i)))
        conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, input_tokens) "
                     "VALUES ('big', 's', 'claude-code', ?, 3000000)", (iso_ago(60),))
        conn.close()
        rc, out = self.run_cli("alerts", "--exit-code")
        self.assertEqual(rc, 1)
        self.assertIn("big", out)
        self.assertEqual(self.run_cli("alerts")[0], 0)

    def test_cli_rejects_bad_arguments(self):
        for argv in (["waste", "--days", "0"], ["alerts", "--factor", "1"],
                     ["alerts", "--factor", "nan"], ["alerts", "--factor", "inf"],
                     ["alerts", "--baseline-days", "-1"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                cli.main(argv)
            self.assertEqual(cm.exception.code, 2)

    def test_mcp_tools(self):
        conn = sqlite3.connect(":memory:", isolation_level=None)
        db.init_db(conn)
        try:
            with mock.patch("prompt_telemetry.mcp_server._sync"):
                self.assertEqual(call_tool(conn, "waste_report", {"days": 3})["window_days"], 3)
                self.assertEqual(call_tool(conn, "anomaly_alerts", {"factor": 4})["factor"], 4.0)
                with self.assertRaises(ValueError):
                    call_tool(conn, "anomaly_alerts", {"factor": 1})
                with self.assertRaises(ValueError):
                    call_tool(conn, "anomaly_alerts", {"factor": "x"})
                with self.assertRaises(ValueError):
                    call_tool(conn, "anomaly_alerts", {"factor": float("nan")})
                with self.assertRaises(ValueError):
                    call_tool(conn, "anomaly_alerts", {"factor": float("inf")})
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
