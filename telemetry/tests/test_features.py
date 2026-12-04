"""Tests for `init --apply` and Prompt Router tier tracking."""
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

from prompt_telemetry import claude, cli, db, insights, install, mcp_server

POSIX = os.name != "nt"

ROUTE = "Done.\n\n↳ balanced → eco · Haiku 5.5 · medium · rename only · saved ~96% in / ~97% out (est.)"


class SandboxCase(unittest.TestCase):
    """Data home, Claude config dir and Copilot home all inside a temp dir."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = {"PROMPT_TELEMETRY_HOME": str(self.tmp / "data"), "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"),
               "COPILOT_HOME": str(self.tmp / "copilot")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.settings = self.tmp / "claude" / "settings.json"
        self.copilot = self.tmp / "copilot" / "hooks" / "prompt_telemetry.json"

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(argv)
        return rc, out.getvalue(), err.getvalue()


class ApplyClaudeTests(SandboxCase):
    def test_creates_settings_and_is_idempotent(self):
        path, added, backup = install.apply_claude()
        self.assertEqual(path, str(self.settings))
        self.assertEqual(added, list(cli.CLAUDE_HOOKS["hooks"]))
        self.assertIsNone(backup)
        self.assertEqual(json.loads(self.settings.read_text()), cli.CLAUDE_HOOKS)
        self.assertEqual(install.apply_claude()[1:], ([], None))

    def test_merges_without_touching_other_settings(self):
        own_stop = {"hooks": [{"type": "command", "command": "notify-send done"}]}
        original = {"model": "opus", "hooks": {"Stop": [own_stop], "PreToolUse": [{"matcher": "Bash", "hooks": []}]}}
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text(json.dumps(original))
        os.chmod(self.settings, 0o640)
        _, added, backup = install.apply_claude()
        merged = json.loads(self.settings.read_text())
        self.assertEqual(merged["model"], "opus")
        self.assertEqual(merged["hooks"]["PreToolUse"], original["hooks"]["PreToolUse"])
        self.assertEqual(merged["hooks"]["Stop"][0], own_stop)  # user's hook kept, first
        self.assertEqual(merged["hooks"]["Stop"][1:], cli.CLAUDE_HOOKS["hooks"]["Stop"])
        self.assertEqual(json.loads(Path(backup).read_text()), original)
        if POSIX:  # Windows has no POSIX modes; ACLs on the profile folder keep files private
            self.assertEqual(os.stat(self.settings).st_mode & 0o777, 0o640)
        self.assertEqual(len(added), 5)

    def test_hand_written_shell_entry_is_not_duplicated(self):
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text(json.dumps({"hooks": {"Stop": [
            {"hooks": [{"type": "command", "command": "prompt_telemetry hook claude"}]}]}}))
        _, added, _ = install.apply_claude()
        self.assertNotIn("Stop", added)
        self.assertEqual(len(json.loads(self.settings.read_text())["hooks"]["Stop"]), 1)

    def test_unsafe_files_are_left_alone(self):
        self.settings.parent.mkdir(parents=True)
        for text in ("{not json", "[]", '{"hooks": []}', '{"hooks": {"Stop": {}}}'):
            with self.subTest(text=text):
                self.settings.write_text(text)
                with self.assertRaises(install.ApplyError):
                    install.apply_claude()
                self.assertEqual(self.settings.read_text(), text)
        self.assertEqual(list(self.settings.parent.glob("*.bak-*")), [])


class ApplyCopilotTests(SandboxCase):
    def test_writes_owned_file_and_replaces_stale_one_with_backup(self):
        path, added, backup = install.apply_copilot()
        self.assertEqual((path, backup), (str(self.copilot), None))
        self.assertEqual(json.loads(self.copilot.read_text()), cli.COPILOT_HOOKS)
        self.assertEqual(install.apply_copilot()[1:], ([], None))
        self.copilot.write_text(json.dumps({"version": 1, "hooks": {}}))
        _, added, backup = install.apply_copilot()
        self.assertEqual(added, list(cli.COPILOT_HOOKS["hooks"]))
        self.assertEqual(json.loads(Path(backup).read_text()), {"version": 1, "hooks": {}})


class ApplyCliTests(SandboxCase):
    def test_init_apply_reports_and_fails_softly(self):
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text("{broken")
        rc, out, err = self.run_cli(["init", "--apply"])
        self.assertEqual(rc, 1)
        self.assertIn("Claude Code hooks: not changed", err)
        self.assertIn("Copilot CLI hooks: added", out)  # one failure does not block the other
        self.assertIn("COPILOT_OTEL_FILE_EXPORTER_PATH", out)
        self.settings.write_text("{}")
        rc, out, _ = self.run_cli(["init", "--apply", "--claude"])
        self.assertEqual(rc, 0)
        self.assertIn("Claude Code hooks: added UserPromptSubmit, Stop, StopFailure, SubagentStop, SessionEnd", out)
        self.assertNotIn("Copilot", out)

    def test_doctor_validates_structure_not_substrings(self):
        self.run_cli(["init"])
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text('{"note": "prompt_telemetry"}')
        out = self.run_cli(["doctor"])[1]
        self.assertIn("WARN Claude hooks", out)
        self.assertIn("missing UserPromptSubmit, Stop, StopFailure, SubagentStop, SessionEnd", out)
        install.apply_claude()
        install.apply_copilot()
        out = self.run_cli(["doctor"])[1]
        self.assertIn("ok   Claude hooks", out)
        self.assertIn("ok   Copilot CLI hooks (optional)", out)


class ParseRouteTests(unittest.TestCase):
    def test_routing_line_variants(self):
        cases = {
            ROUTE: ("balanced", "eco", "medium", 0),
            "x\n↳ smart → smart · Opus 5.5 · high · STE · escalated: needs design": ("smart", "smart", "high", 1),
            "↳ eco → balanced · GPT-6.1 Terra · medium (agent default) · fallback: no match": ("eco", "balanced", "medium", 0),
            "↳ off → balanced · Sonnet 5.5 · medium · routing off": ("off", "balanced", "medium", 0),
            "hi\n↳ balanced → router · Haiku 5.5 · low · trivial question · saved ~98% in": ("balanced", "router", "low", 0),
            "↳ a → eco · Haiku · low · one\n↳ b → smart · Opus · high · two": ("b", "smart", "high", 0),
        }
        for text, want in cases.items():
            with self.subTest(text=text):
                self.assertEqual(claude.parse_route(text), want)

    def test_non_routing_text(self):
        for text in (None, "", "no arrow here", "↳ just an arrow", "↳ a → b · model · Speedy · x", "↳ a → b · model · x"):
            with self.subTest(text=text):
                self.assertIsNone(claude.parse_route(text))


def assistant(mid, ts, text, sidechain=False, model="claude-haiku-5-5", inp=1_000_000):
    return json.dumps({"type": "assistant", "sessionId": "s1", "timestamp": ts, "isSidechain": sidechain,
                       "message": {"id": mid, "model": model, "content": [{"type": "text", "text": text}],
                                   "usage": {"input_tokens": inp, "output_tokens": 0}}})


class RouteIngestTests(SandboxCase):
    def setUp(self):
        super().setUp()
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        self.tp = self.tmp / "t.jsonl"
        self.tp.write_text("")

    def prompt(self, text="go"):
        claude.handle_hook({"hook_event_name": "UserPromptSubmit", "session_id": "s1", "prompt": text,
                            "transcript_path": str(self.tp), "cwd": str(self.tmp)})
        return self.conn.execute("SELECT prompt_id FROM prompts ORDER BY rowid DESC LIMIT 1").fetchone()[0]

    def append(self, *lines):
        with open(self.tp, "a") as f:
            f.write("".join(line + "\n" for line in lines))

    def route_of(self, pid):
        return self.conn.execute("SELECT route_strategy, route_tier, route_effort, route_escalated "
                                 "FROM prompts WHERE prompt_id=?", (pid,)).fetchone()

    def test_main_thread_routing_line_is_stored_and_sidechain_ignored(self):
        pid = self.prompt()
        ts = db.now_iso()
        self.append(assistant("m1", ts, ROUTE),
                    assistant("m2", ts, "↳ x → smart · Opus 5.5 · high · fake", sidechain=True))
        claude.ingest_transcript(self.conn, str(self.tp))
        self.assertEqual(self.route_of(pid), ("balanced", "eco", "medium", 0))
        self.assertIsNone(self.conn.execute("SELECT prompt_preview FROM prompts WHERE prompt_preview LIKE '%↳%'")
                          .fetchone())

    def unrouted(self, n=5, inp=200_000, out=1000, start=0):
        """Finished unrouted Claude Code prompts, the comparison group."""
        for i in range(start, start + n):
            self.conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, status, llm_call_count, "
                              "input_tokens, output_tokens) VALUES (?, 's1', 'claude-code', ?, 'done', 1, ?, ?)",
                              (f"u{i}", db.now_iso(), inp, out))

    def test_token_savings_against_unrouted_prompts(self):
        eco = self.prompt("rename")
        self.append(assistant("m1", db.now_iso(), ROUTE, inp=50_000))
        claude.ingest_transcript(self.conn, str(self.tp))
        smart = self.prompt("design")
        self.append(assistant("m2", db.now_iso(), "↳ balanced → smart · Opus 5.5 · medium · design",
                              model="claude-opus-5-5"),
                    assistant("m3", db.now_iso(), "partial", model="mystery-model"))  # any model counts
        claude.ingest_transcript(self.conn, str(self.tp))
        self.prompt("unrouted")  # still open, no calls: not in the comparison group
        self.unrouted(n=4)
        data = insights.routing_savings(self.conn, days=1)
        groups = {(g["strategy"], g["tier"]): g for g in data["groups"]}
        self.assertEqual(groups[("balanced", "eco")]["avg_input_tokens"], 50_000)
        self.assertEqual(groups[("balanced", "smart")]["avg_input_tokens"], 2_000_000)
        self.assertIsNone(data["unrouted"])  # 4 < MIN_UNROUTED_PROMPTS: no comparison
        self.assertIsNone(groups[("balanced", "eco")]["saved_input_pct"])
        self.assertEqual((data["unrouted_claude_prompts"], data["min_unrouted_prompts"]), (4, 5))
        self.unrouted(n=1, start=4)
        data = insights.routing_savings(self.conn, days=1)
        groups = {(g["strategy"], g["tier"]): g for g in data["groups"]}
        self.assertEqual(data["unrouted"], {"prompts": 5, "avg_input_tokens": 200_000, "avg_output_tokens": 1000})
        self.assertEqual((groups[("balanced", "eco")]["saved_input_pct"],
                          groups[("balanced", "eco")]["saved_output_pct"]), (75.0, 100.0))
        self.assertEqual(groups[("balanced", "smart")]["saved_input_pct"], -900.0)  # a bigger tier costs more
        self.assertEqual((data["total"]["prompts"], data["total"]["avg_input_tokens"]), (2, 1_025_000))
        self.assertEqual(data["total"]["saved_input_pct"], -412.5)
        self.assertEqual({eco, smart}, {r[0] for r in self.conn.execute(
            "SELECT prompt_id FROM prompts WHERE route_tier IS NOT NULL")})
        self.assertNotIn("usd", json.dumps(data))

    def test_cli_and_mcp_surfaces(self):
        pid = self.prompt()
        self.append(assistant("m1", db.now_iso(), ROUTE, inp=50_000))
        claude.ingest_transcript(self.conn, str(self.tp))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["routing", "--days", "1"]), 0)
        self.assertIn("No comparison: fewer than 5 unrouted", out.getvalue())
        self.unrouted()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["routing", "--days", "1"]), 0)
            self.assertEqual(cli.main(["routing", "--days", "1", "--json"]), 0)
            cli.main(["stats", "--days", "1", "--by", "tier"])
        self.assertIn("75.0%", out.getvalue())
        self.assertIn("Compared with 5 unrouted Claude Code prompts", out.getvalue())
        self.assertIn('"saved_input_pct": 75.0', out.getvalue())
        self.assertIn("balanced -> eco", out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["routing", "--baseline", "claude-opus-5-5"])  # option removed in 2.0.0
        with mock.patch.object(mcp_server, "_sync"):
            data = mcp_server.call_tool(self.conn, "routing_savings", {"days": 1})
            turns = [t for t in mcp_server.call_tool(self.conn, "turn_summary", {}) if t["prompt_id"] == pid]
            with self.assertRaises(ValueError):
                mcp_server.call_tool(self.conn, "routing_savings", {"days": 0})
        self.assertEqual(data["total"]["saved_input_pct"], 75.0)
        self.assertEqual(turns[0]["route_tier"], "eco")


class SchemaUpgradeTests(unittest.TestCase):
    def test_version_4_database_gains_route_columns(self):
        conn = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(conn.close)
        db.init_db(conn)
        for v in db.VIEWS:  # a version 4 database had no views
            conn.execute(f"DROP VIEW {v}")
        conn.execute("ALTER TABLE prompts DROP COLUMN route_tier")
        conn.execute("PRAGMA user_version=4")
        self.assertTrue(db._needs_init(conn))
        db.init_db(conn)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(prompts)")}
        self.assertLessEqual({"route_strategy", "route_tier", "route_effort", "route_escalated"}, cols)


if __name__ == "__main__":
    unittest.main()
