"""Tests for the PR AI-usage summary."""
import json
import os
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)
from test_manage import DataCase, ago

from prompt_telemetry import budget, db, insights, mcp_server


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
        self.assertEqual(u["total_tokens"], 2200)
        self.assertNotIn("cost_usd", u)
        md = insights.pr_markdown(u)
        for text in ("### AI usage", "| Prompts | 2 in 1 session (", "claude-sonnet-5-5 (2)", "| Total tokens | 2.2K |",
                     "2 · 1 failed turns", "| Router tiers | eco (1) |", "Token counts only; no prompt text"):
            self.assertIn(text, md)
        self.assertNotIn("hello", md)  # previews are never included
        self.assertEqual(insights.pr_trailer(u), "AI-Usage: 2 prompts, 2.2K tokens, claude-sonnet-5-5")
        empty = insights.pr_usage(self.conn, "repo-a", "nope")
        self.assertIn("No AI usage recorded", insights.pr_markdown(empty))
        self.assertEqual(insights.pr_trailer(empty), "AI-Usage: none recorded")

    def test_copilot_units_and_mixed_trailer(self):
        u = {"prompts": 3, "models": {"a": 2, "b": 1}, "total_tokens": 1_500_000, "ai_units": 2.0}
        self.assertEqual(insights.pr_trailer(u), "AI-Usage: 3 prompts, 1.5M tokens + 2 AIU, a +1")
        self.assertIn("1.5M · 2 AI units (Copilot)", insights.pr_markdown({
            **insights.pr_usage(self.conn, "repo-a", "feat/x"), "total_tokens": 1_500_000, "ai_units": 2.0}))
        self.assertEqual([budget.tokens(v) for v in (0, 999, 1500, 2_500_000, 3e9)], ["0", "999", "1.5K", "2.5M", "3.0B"])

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
