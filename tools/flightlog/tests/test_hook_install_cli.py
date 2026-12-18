"""Tests for Claude/Copilot hooks, install/uninstall, and all CLI subcommands."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_flightlog import cli, hook, install, ledger


class HookInstallCliTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "fl-home"
        self.claude_dir = self.root / "claude"
        self.copilot_dir = self.root / "copilot"
        self.repo = self.root / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "-C", str(self.repo), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "config", "user.email", "t@e.com"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "config", "user.name", "Test"], check=True)
        (self.repo / "main.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "main.py"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-m", "init"], check=True)

        patcher = mock.patch.dict(
            os.environ,
            {
                "PROMPTSUITE_FLIGHTLOG_HOME": str(self.home),
                "CLAUDE_CONFIG_DIR": str(self.claude_dir),
                "COPILOT_HOME": str(self.copilot_dir),
            },
            clear=False,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run_cli(self, *args: str, stdin_text: str | None = None) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if stdin_text is not None:
                with mock.patch("sys.stdin", io.StringIO(stdin_text)):
                    rc = cli.main(list(args))
            else:
                rc = cli.main(list(args))
        return rc, out.getvalue(), err.getvalue()

    def test_install_uninstall_and_error_guards(self) -> None:
        # Dry run writes nothing
        rc, out, _ = self._run_cli("init")
        self.assertEqual(rc, 0)
        self.assertIn("Dry run", out)
        self.assertFalse(Path(install.claude_settings_path()).exists())

        # Pre-existing user hook is preserved
        Path(install.claude_settings_path()).parent.mkdir(parents=True, exist_ok=True)
        Path(install.claude_settings_path()).write_text(
            json.dumps({"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "keep-user"}]}]}}),
            encoding="utf-8",
        )
        rc, out, _ = self._run_cli("init", "--apply")
        self.assertEqual(rc, 0)
        self.assertIn("Applied hooks", out)
        # Idempotent second apply
        rc, out, _ = self._run_cli("init", "--apply")
        self.assertIn("already installed", out)

        status = install.hook_status()
        self.assertEqual(status["claude_code"]["status"], "installed")
        self.assertEqual(status["copilot_cli"]["status"], "installed")

        # Corrupt JSON refuses to overwrite
        Path(install.claude_settings_path()).write_text("{bad json", encoding="utf-8")
        rc, _, err = self._run_cli("init", "--claude", "--apply")
        self.assertEqual(rc, 1)
        self.assertIn("not valid JSON", err)
        self.assertTrue(install.hook_status()["claude_code"]["status"].startswith("error"))

        # Uninstall copilot keeps nothing behind; purge refuses unsafe home dir
        Path(install.claude_settings_path()).write_text("{}\n", encoding="utf-8")
        rc, out, _ = self._run_cli("uninstall", "--copilot")
        self.assertEqual(rc, 0)
        self.assertFalse(Path(install.copilot_hooks_path()).exists())
        with mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG_HOME": str(Path.home())}):
            rc_bad, _, err_bad = self._run_cli("uninstall", "--purge", "--yes")
            self.assertEqual(rc_bad, 1)
            self.assertIn("refusing to purge", err_bad)

    def test_claude_and_copilot_hooks_file_hashes_transcripts_and_failures(self) -> None:
        self._run_cli("init", "--apply")
        # While off, hooks do nothing
        self.assertEqual(hook.run_hook(["claude"], json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "off"})), 0)
        self.assertEqual(ledger.list_segments(), [])

        self._run_cli("on")
        afile = self.root / "anchors.jsonl"
        self._run_cli("anchor", "set", "--file", str(afile))

        # Env bypass ignores hook
        with mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG": "0"}):
            self.assertEqual(hook.run_hook(["claude"], json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "skip"})), 0)

        transcript = self.root / "transcript.jsonl"
        target_file = self.repo / "main.py"
        aws = "AKIA" + "IOSFODNN7EXAMPLE"

        # 1. SessionStart
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "SessionStart", "session_id": "s1", "cwd": str(self.repo)}))
        # 2. UserPromptSubmit with secret -> scrubbed
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "s1", "cwd": str(self.repo), "prompt": f"use {aws}"}))
        # 3. PreToolUse + modify file + PostToolUse -> captures before & after SHA-256!
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "PreToolUse", "session_id": "s1", "cwd": str(self.repo), "tool_use_id": "t1", "tool_name": "Edit", "tool_input": {"file_path": str(target_file)}}))
        target_file.write_text("x = 2\n", encoding="utf-8")
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "PostToolUse", "session_id": "s1", "cwd": str(self.repo), "tool_use_id": "t1", "tool_name": "Edit", "tool_input": {"file_path": str(target_file)}, "tool_response": "ok"}))
        # 4. PostToolUseFailure + SubagentStart/Stop
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "PostToolUseFailure", "session_id": "s1", "cwd": str(self.repo), "tool_name": "Bash", "tool_input": {"command": "false"}, "error": "exit 1"}))
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "SubagentStart", "session_id": "s1", "cwd": str(self.repo), "agent_id": "sub1", "agent_type": "research"}))
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "SubagentStop", "session_id": "s1", "cwd": str(self.repo), "agent_id": "sub1"}))
        # 5. Transcript + Stop + SessionEnd
        transcript.write_text(
            json.dumps({"type": "assistant", "message": {"model": "claude-sonnet", "stop_reason": "end_turn", "content": [{"type": "text", "text": "Done!"}, {"type": "tool_use", "name": "Edit"}], "usage": {"input_tokens": 10, "output_tokens": 5}}}) + "\n",
            encoding="utf-8",
        )
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "Stop", "session_id": "s1", "cwd": str(self.repo), "transcript_path": str(transcript)}))
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "SessionEnd", "session_id": "s1", "cwd": str(self.repo), "transcript_path": str(transcript)}))

        # Copilot events
        hook.run_hook(["copilot", "sessionStart"], json.dumps({"sessionId": "c1", "cwd": str(self.repo)}))
        hook.run_hook(["copilot", "userPromptSubmitted"], json.dumps({"sessionId": "c1", "cwd": str(self.repo), "prompt": "check"}))
        hook.run_hook(["copilot", "preToolUse"], json.dumps({"sessionId": "c1", "cwd": str(self.repo), "toolName": "edit", "toolArgs": json.dumps({"path": "main.py"})}))
        hook.run_hook(["copilot", "postToolUse"], json.dumps({"sessionId": "c1", "cwd": str(self.repo), "toolName": "edit", "toolArgs": json.dumps({"path": "main.py"}), "toolResult": "done"}))
        hook.run_hook(["copilot", "errorOccurred"], json.dumps({"sessionId": "c1", "cwd": str(self.repo), "error": "timeout"}))
        hook.run_hook(["copilot", "sessionEnd"], json.dumps({"sessionId": "c1", "cwd": str(self.repo)}))

        # Secret never persisted anywhere in home
        all_text = "".join(p.read_bytes().decode("utf-8", "replace") for p in self.home.rglob("*") if p.is_file())
        self.assertNotIn(aws, all_text)

        # File touches recorded with changed=True
        files = ledger.query_files(flight_id="s1")
        post_touch = [f for f in files if f["phase"] == "post"]
        self.assertTrue(post_touch and post_touch[0]["before_sha256"] != post_touch[0]["after_sha256"])

        # Anchors auto-written on SessionEnd
        self.assertTrue(afile.is_file())

        # Fail-open logs gap + flushes recorder_gap on next hook; fail-closed emits block/deny
        with mock.patch("promptsuite_flightlog.hook._handle_event", side_effect=RuntimeError("disk full")):
            self.assertEqual(hook.run_hook(["claude"], json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "x"})), 0)
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "s1", "cwd": str(self.repo), "prompt": "recovered"}))
        self.assertTrue(any(e["kind"] == "recorder_gap" for e in ledger.flight_timeline("system")))

        self._run_cli("config", "fail-closed", "on")
        buf = io.StringIO()
        with mock.patch("promptsuite_flightlog.hook._handle_event", side_effect=RuntimeError("locked")), contextlib.redirect_stdout(buf):
            hook.run_hook(["claude"], json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}}))
        self.assertEqual(json.loads(buf.getvalue())["hookSpecificOutput"]["permissionDecision"], "deny")

        buf2 = io.StringIO()
        with mock.patch("promptsuite_flightlog.hook._handle_event", side_effect=RuntimeError("locked")), contextlib.redirect_stdout(buf2):
            hook.run_hook(["copilot", "userPromptSubmitted"], json.dumps({"prompt": "hi"}))
        self.assertEqual(json.loads(buf2.getvalue())["permissionDecision"], "deny")

        # Garbage / empty inputs
        self.assertEqual(hook.run_hook(["claude"], ""), 0)
        self.assertEqual(hook.run_hook(["claude"], "[]"), 0)
        self.assertEqual(hook.run_hook(["other"], "{}"), 0)

    def test_cli_commands_end_to_end(self) -> None:
        self._run_cli("init", "--apply")
        self._run_cli("on")
        hook.run_hook(["claude"], json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "cli-1", "cwd": str(self.repo), "prompt": "build feature"}))

        with mock.patch.object(cli.sys, "version_info", (3, 13, 0)):
            rc, out, _ = self._run_cli("doctor", "--json")
            self.assertEqual(rc, 0, out)
            self.assertTrue(json.loads(out)["ok"])
            self.assertEqual(self._run_cli("doctor")[0], 0)
        with mock.patch.object(cli.sys, "version_info", (3, 12, 0)):
            self.assertEqual(self._run_cli("doctor")[0], 1)

        self.assertEqual(self._run_cli("-V")[0], 0)
        self.assertEqual(self._run_cli("--info")[0], 0)
        self.assertEqual(self._run_cli("--info", "--json")[0], 0)
        self.assertEqual(self._run_cli("status")[0], 0)
        self.assertEqual(self._run_cli("status", "--json")[0], 0)
        self.assertEqual(self._run_cli("flights")[0], 0)
        self.assertEqual(self._run_cli("flights", "--json")[0], 0)
        self.assertEqual(self._run_cli("timeline", "last")[0], 0)
        self.assertEqual(self._run_cli("timeline", "missing")[0], 1)
        self.assertEqual(self._run_cli("show", "last")[0], 0)
        self.assertEqual(self._run_cli("show", "99999")[0], 1)
        self.assertEqual(self._run_cli("search", "build")[0], 0)
        self.assertEqual(self._run_cli("files")[0], 0)
        self.assertEqual(self._run_cli("stats")[0], 0)
        self.assertEqual(self._run_cli("mark", "incident note", "--severity", "incident", "--tag", "inc-9")[0], 0)
        self.assertEqual(self._run_cli("pin", "last", "--reason", "hold", "--tag", "inc-9")[0], 0)
        self.assertEqual(self._run_cli("unpin", "last")[0], 0)

        afile = self.root / "cli-anchor.jsonl"
        self.assertEqual(self._run_cli("anchor", "set", "--file", str(afile))[0], 0)
        self.assertEqual(self._run_cli("anchor")[0], 0)
        self.assertEqual(self._run_cli("anchor", "show")[0], 0)
        self.assertEqual(self._run_cli("verify")[0], 0)
        self.assertEqual(self._run_cli("verify", "--json")[0], 0)

        bpath = self.root / "cli-bundle.zip"
        self.assertEqual(self._run_cli("bundle", "--last", "--mode", "proof-only", "-o", str(bpath))[0], 0)
        self.assertEqual(self._run_cli("verify-bundle", str(bpath))[0], 0)
        dpath = self.root / "disc.json"
        self.assertEqual(self._run_cli("disclose", "last", "-o", str(dpath))[0], 0)
        # Note last event may be pin/mark; test disclosing seq 2
        self.assertEqual(self._run_cli("disclose", "2", "-o", str(dpath))[0], 0)
        self.assertEqual(self._run_cli("verify-disclosure", str(bpath), str(dpath))[0], 0)

        rpath = self.root / "report.html"
        self.assertEqual(self._run_cli("report", "--last", "--format", "html", "-o", str(rpath))[0], 0)
        self.assertTrue(rpath.is_file())
        self.assertEqual(self._run_cli("report", "--last", "--days", "7")[0], 0)

        self.assertEqual(self._run_cli("config", "show")[0], 0)
        self.assertEqual(self._run_cli("config", "preset", "forensic")[0], 0)
        self.assertEqual(self._run_cli("config", "git-checkpoints", "off")[0], 0)
        self.assertEqual(self._run_cli("config", "retention", "--max-mb", "100", "--max-days", "30")[0], 0)
        self.assertEqual(self._run_cli("config", "signing", "--clear")[0], 0)
        self.assertEqual(self._run_cli("prune", "--dry-run")[0], 0)
        self.assertEqual(self._run_cli("reindex")[0], 0)
        self.assertEqual(self._run_cli("off")[0], 0)
        self.assertEqual(self._run_cli("anchor", "clear")[0], 0)
        self.assertEqual(self._run_cli("uninstall", "--purge", "--yes")[0], 0)
        self.assertFalse(self.home.exists())
