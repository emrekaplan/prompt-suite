"""Tests for the model-fit advisor and the PR AI-usage summary."""
import json
import os
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)
from test_manage import DataCase, ago

from prompt_telemetry import db, insights, mcp_server


class ModelFitTests(DataCase):
    def setUp(self):
        super().setUp()
        t = ago(1)
        # small Opus turn: 1000 in + 100 out -> $0.006; Sonnet $0.003; Haiku $0.00015
        self.prompt("small", t)
        self.call("small", "c1", t, model="claude-opus-5-5")
        # big Opus turn: too many tool calls
        self.prompt("big", t)
        self.call("big", "c2", t, model="claude-opus-5-5")
        for n in range(3):
            self.conn.execute("INSERT INTO tool_calls (call_key, prompt_id, status) VALUES (?,?,?)",
                              (f"tool{n}", "big", "ok"))
        db.recompute_prompt(self.conn, "big")
        # small Sonnet turn with a Haiku subagent call that stays as it is
        self.prompt("son", t)
        self.call("son", "c3", t, model="claude-sonnet-5-5")
        self.call("son", "c4", t, model="claude-haiku-5-5")
        # unfinished and Copilot turns are ignored
        self.prompt("open", t)
        self.call("open", "c5", t, model="claude-opus-5-5")
        self.conn.execute("UPDATE prompts SET status='error' WHERE prompt_id='open'")

    def test_latest_models_come_from_the_price_table(self):
        self.assertEqual(insights.latest_models(self.conn), ["claude-sonnet-5-5", "claude-haiku-5-5"])
        self.assertEqual(insights.latest_models(self.conn, ("opus",)), ["claude-opus-5-5"])

    def test_small_turns_are_repriced(self):
        data = insights.model_fit(self.conn, 30)
        g = {r["model"]: r for r in data["groups"]}
        opus = g["claude-opus-5-5"]
        self.assertEqual((opus["prompts"], opus["small_prompts"]), (2, 1))
        self.assertEqual(opus["alternatives"]["claude-sonnet-5-5"],
                         {"prompts": 1, "actual_usd": 0.006, "cost_usd": 0.003, "saved_usd": 0.003, "saved_pct": 50.0})
        self.assertEqual(opus["alternatives"]["claude-haiku-5-5"]["saved_pct"], 97.5)
        son = g["claude-sonnet-5-5"]
        self.assertEqual(son["alternatives"]["claude-sonnet-5-5"]["prompts"], 0)  # not pricier than itself
        h = son["alternatives"]["claude-haiku-5-5"]
        self.assertEqual(h["prompts"], 1)
        self.assertAlmostEqual(h["cost_usd"], 2 * 0.00015)  # main call moved, Haiku call unchanged
        self.assertNotIn("open", json.dumps(data))

    def test_thresholds_targets_and_errors(self):
        data = insights.model_fit(self.conn, 30, max_tools=5, targets=["claude-sonnet-5-5"])
        self.assertEqual(data["targets"], ["claude-sonnet-5-5"])
        self.assertEqual(data["groups"][0]["alternatives"]["claude-sonnet-5-5"]["prompts"], 2)
        self.assertEqual(insights.model_fit(self.conn, 30, max_output=50)["groups"][0]["small_prompts"], 0)
        with self.assertRaises(ValueError):
            insights.model_fit(self.conn, 30, targets=["nope"])

    def test_cli_and_mcp(self):
        rc, out, _ = self.cli(["model-fit"])
        self.assertEqual(rc, 0)
        self.assertIn("claude-haiku-5-5", out)
        self.assertIn("97.5%", out)
        self.assertIn("Estimate", out)
        self.assertIn('"targets"', self.cli(["model-fit", "--json", "--to", "claude-sonnet-5-5"])[1])
        self.assertIn("No small turns", self.cli(["model-fit", "--max-output", "1"])[1])
        self.assertEqual(self.cli(["model-fit", "--to", "nope"])[0], 2)
        res = mcp_server.call_tool(self.conn, "model_fit", {"days": 30})
        self.assertEqual(res["max_tool_calls"], 2)


class PrSummaryTests(DataCase):
    def setUp(self):
        super().setUp()
        t = ago(1)
        for pid, sess, branch in (("a", "s1", "feat/x"), ("b", "s1", "feat/x"), ("c", "s2", "main")):
            db.upsert_session(self.conn, sess, "claude-code", t, repo="repo-a", branch=branch)
            self.prompt(pid, t, session=sess, route=("balanced", "eco", "low") if pid == "a" else None)
            self.call(pid, f"k{pid}", t, model="claude-sonnet-5-5", tool=f"tool{pid}")
        self.conn.execute("UPDATE prompts SET status='error' WHERE prompt_id='b'")

    def test_usage_markdown_and_trailer(self):
        u = insights.pr_usage(self.conn, "repo-a", "feat/x")
        self.assertEqual((u["prompts"], u["sessions"], u["tool_calls"], u["failed_prompts"]), (2, 1, 2, 1))
        self.assertEqual(u["models"], {"claude-sonnet-5-5": 2})
        self.assertEqual(u["route_tiers"], {"eco": 1})
        self.assertEqual(u["cost_usd"], 0.006)
        md = insights.pr_markdown(u)
        for text in ("### AI usage", "| Prompts | 2 in 1 session (", "claude-sonnet-5-5 (2)", "$0.01 API-equivalent",
                     "2 · 1 failed turns", "| Router tiers | eco (1) |", "no prompt text"):
            self.assertIn(text, md)
        self.assertNotIn("hello", md)  # previews are never included
        self.assertEqual(insights.pr_trailer(u), "AI-Usage: 2 prompts, $0.01 est., claude-sonnet-5-5")
        empty = insights.pr_usage(self.conn, "repo-a", "nope")
        self.assertIn("No AI usage recorded", insights.pr_markdown(empty))
        self.assertEqual(insights.pr_trailer(empty), "AI-Usage: none recorded")

    def test_copilot_units_and_mixed_trailer(self):
        u = {"prompts": 3, "models": {"a": 2, "b": 1}, "cost_usd": 1.5, "ai_units": 2.0, "cost_incomplete": True}
        self.assertEqual(insights.pr_trailer(u), "AI-Usage: 3 prompts, $1.50 est. + 2 AIU, a +1")
        self.assertEqual(insights._cost_text(u), "$1.50 API-equivalent + 2 AI units (Copilot) (some calls unpriced)")
        self.assertEqual(insights._cost_text({**u, "cost_usd": 0, "cost_incomplete": False}), "2 AI units (Copilot)")
        self.assertEqual([insights._n(v) for v in (999, 1500, 2_500_000, 3e9)], ["999", "1.5K", "2.5M", "3.0B"])

    def test_cli_from_git_checkout_and_flags(self):
        repo = self.tmp / "repo-a"
        (repo / ".git").mkdir(parents=True)
        (repo / ".git" / "HEAD").write_text("ref: refs/heads/feat/x\n")
        with mock.patch("os.getcwd", return_value=str(repo)):
            rc, out, _ = self.cli(["pr-summary"])
            self.assertEqual(rc, 0)
            self.assertIn("| Prompts | 2 in 1 session", out)
            self.assertTrue(self.cli(["pr-summary", "--format", "trailer"])[1].startswith("AI-Usage: 2 prompts"))
            self.assertEqual(json.loads(self.cli(["pr-summary", "--format", "json", "--branch", "main"])[1])["prompts"], 1)
        with mock.patch("os.getcwd", return_value=os.path.abspath(os.sep)):
            self.assertEqual(self.cli(["pr-summary"])[0], 2)
        self.assertIn("2 in 1 session", self.cli(["pr-summary", "--repo", "repo-a", "--branch", "feat/x",
                                                  "--days", "7"])[1])

    def test_mcp_tool(self):
        res = mcp_server.call_tool(self.conn, "pr_summary", {"repo": "repo-a", "branch": "feat/x"})
        self.assertEqual(res["prompts"], 2)
        self.assertIn("### AI usage", res["markdown"])
        self.assertTrue(res["trailer"].startswith("AI-Usage:"))
        with self.assertRaises(ValueError):
            mcp_server.call_tool(self.conn, "pr_summary", {"repo": "", "branch": "x"})
