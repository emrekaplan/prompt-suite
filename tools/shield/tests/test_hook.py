"""Tests for promptsuite_shield.hook (Claude Code & Copilot CLI, fail-open/closed)."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_shield import clipboard, config, hook, store


class HookTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "shield-home"
        self.env_patch = mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD_HOME": str(self.home)}, clear=False)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        os.environ.pop("PROMPTSUITE_SHIELD", None)
        cfg = config.default_config()
        cfg["enabled"] = True
        config.save_config(cfg)

    def test_claude_user_prompt_submit_hard_and_soft_blocks(self) -> None:
        # Clean prompt allowed
        self.assertIsNone(
            hook.handle_claude_payload({"hook_event_name": "UserPromptSubmit", "prompt": "explain asyncio"})
        )
        self.assertIsNone(hook.handle_claude_payload({"hook_event_name": "UserPromptSubmit", "prompt": ""}))
        self.assertIsNone(hook.handle_claude_payload({"hook_event_name": "Unknown"}))

        # High-confidence secret -> hard block even on repeat
        secret = "AKIA" + "IOSFODNN7EXAMPLE"
        payload = {"hook_event_name": "UserPromptSubmit", "prompt": f"key {secret}", "cwd": self.tmp.name}
        r1 = hook.handle_claude_payload(payload)
        assert r1 is not None
        self.assertEqual(r1["decision"], "block")
        self.assertNotIn(secret, r1["reason"])
        self.assertIn("PROMPTSUITE_SHIELD=0", r1["reason"])
        r2 = hook.handle_claude_payload(payload)
        assert r2 is not None
        self.assertEqual(r2["decision"], "block")

        # Medium PII (SSN) -> soft block then re-submit-once allows and records override
        ssn_payload = {"hook_event_name": "UserPromptSubmit", "prompt": "ssn 123-45-6789", "cwd": self.tmp.name}
        cfg = config.load_config()
        cfg["copy_redacted"] = True
        config.save_config(cfg)
        with mock.patch.object(clipboard, "write_clipboard") as m_clip:
            b1 = hook.handle_claude_payload(ssn_payload)
            assert b1 is not None
            self.assertEqual(b1["decision"], "block")
            self.assertIn("copied to clipboard", b1["reason"])
            self.assertIn("re-submit unchanged", b1["reason"])
            m_clip.assert_called_once()
        # Re-submit unchanged -> allowed!
        self.assertIsNone(hook.handle_claude_payload(ssn_payload))
        actions = [e["action"] for e in store.read_events()]
        self.assertIn("override", actions)

        # Clipboard error degrades gracefully
        with mock.patch.object(clipboard, "write_clipboard", side_effect=clipboard.ClipboardError("no clip")):
            b2 = hook.handle_claude_payload(ssn_payload)
            assert b2 is not None
            self.assertIn("saved to", b2["reason"])

    def test_claude_pre_tool_use_ask_and_deny_and_write_scan(self) -> None:
        # Bash dangerous command -> ask by default
        res = hook.handle_claude_payload(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Bash",
                "tool_input": {"command": "rm -rf /"},
                "cwd": self.tmp.name,
            }
        )
        assert res is not None
        self.assertEqual(res["hookSpecificOutput"]["permissionDecision"], "ask")

        # Sensitive file read -> ask by default
        res_file = hook.handle_claude_payload(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Read",
                "tool_input": {"file_path": "/home/u/.ssh/id_rsa"},
            }
        )
        assert res_file is not None
        self.assertEqual(res_file["hookSpecificOutput"]["permissionDecision"], "ask")

        # Write / MultiEdit containing secret -> flagged
        res_write = hook.handle_claude_payload(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "MultiEdit",
                "tool_input": {
                    "file_path": "src/config.py",
                    "edits": [{"new_string": 'k = "AKIAIOSFODNN7EXAMPLE"'}],
                },
            }
        )
        assert res_write is not None
        self.assertEqual(res_write["hookSpecificOutput"]["permissionDecision"], "ask")

        # Per-rule deny overrides default ask
        cfg = config.load_config()
        cfg["rule_actions"]["cmd_rm_rf_root"] = "deny"
        config.save_config(cfg)
        res_deny = hook.handle_claude_payload(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Bash",
                "tool_input": {"command": "rm -rf /"},
            }
        )
        assert res_deny is not None
        self.assertEqual(res_deny["hookSpecificOutput"]["permissionDecision"], "deny")

        # Clean tool call or invalid tool_input -> None (never returns allow)
        self.assertIsNone(
            hook.handle_claude_payload(
                {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls -la"}}
            )
        )
        self.assertIsNone(
            hook.handle_claude_payload({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": "bad"})
        )

        # Surface disabled -> None
        cfg["surfaces"]["tools"] = False
        cfg["surfaces"]["prompts"] = False
        config.save_config(cfg)
        self.assertIsNone(
            hook.handle_claude_payload(
                {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "rm -rf /"}}
            )
        )
        self.assertIsNone(
            hook.handle_claude_payload(
                {"hook_event_name": "UserPromptSubmit", "prompt": "AKIAIOSFODNN7EXAMPLE"}
            )
        )

    def test_copilot_hooks_and_run_hook_fail_open_and_fail_closed(self) -> None:
        # Prompt block
        r = hook.handle_copilot_payload(
            {"prompt": "secret AKIAIOSFODNN7EXAMPLE", "cwd": self.tmp.name},
            event_name="userPromptSubmitted",
        )
        assert r is not None
        self.assertEqual(r["permissionDecision"], "deny")
        self.assertIsNone(hook.handle_copilot_payload({"prompt": "hi"}, event_name="userPromptSubmitted"))
        self.assertIsNone(hook.handle_copilot_payload({"prompt": ""}, event_name="userPromptSubmitted"))
        self.assertIsNone(hook.handle_copilot_payload({}, event_name="other"))

        # PreToolUse with JSON-string toolArgs and dict toolArgs
        r_tool = hook.handle_copilot_payload(
            {"toolName": "bash", "toolArgs": json.dumps({"command": "git reset --hard"})},
            event_name="preToolUse",
        )
        assert r_tool is not None
        self.assertEqual(r_tool["permissionDecision"], "ask")

        r_edit = hook.handle_copilot_payload(
            {"toolName": "edit", "toolArgs": {"filePath": "a.py", "new_str": "AKIAIOSFODNN7EXAMPLE"}},
            event_name="preToolUse",
        )
        assert r_edit is not None
        self.assertEqual(r_edit["permissionDecision"], "ask")

        # Invalid toolArgs -> None
        self.assertIsNone(hook.handle_copilot_payload({"toolName": "bash", "toolArgs": "{bad"}, event_name="preToolUse"))
        self.assertIsNone(hook.handle_copilot_payload({"toolName": "bash", "toolArgs": 123}, event_name="preToolUse"))
        self.assertIsNone(hook.handle_copilot_payload({"toolName": "bash", "toolArgs": {"command": "echo hi"}}, event_name="preToolUse"))

        # run_hook normal + empty + non-dict + unknown client
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            self.assertEqual(hook.run_hook(["claude"], stdin_text=""), 0)
            self.assertEqual(hook.run_hook(["claude"], stdin_text="[1, 2]"), 0)
            self.assertEqual(hook.run_hook(["other"], stdin_text="{}"), 0)
            self.assertEqual(
                hook.run_hook(
                    ["copilot", "preToolUse"],
                    stdin_text=json.dumps({"toolName": "bash", "toolArgs": {"command": "rm -rf /"}}),
                ),
                0,
            )
        self.assertIn("permissionDecision", buf.getvalue())

        # Fail-open by default on exception
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf), mock.patch.object(hook, "handle_claude_payload", side_effect=RuntimeError("boom")):
            self.assertEqual(
                hook.run_hook(["claude"], stdin_text=json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "x"})),
                0,
            )
        self.assertEqual(buf.getvalue(), "")
        self.assertTrue(store.read_recent_errors(3))

        # Fail-closed emits block/ask on exception
        cfg = config.load_config()
        cfg["fail_closed"] = True
        config.save_config(cfg)
        for argv, raw, want_key in (
            (["claude"], json.dumps({"hook_event_name": "UserPromptSubmit"}), "decision"),
            (["claude"], json.dumps({"hook_event_name": "PreToolUse"}), "hookSpecificOutput"),
            (["copilot", "preToolUse"], "{bad json", "permissionDecision"),
            (["copilot", "userPromptSubmitted"], "{bad json", "permissionDecision"),
        ):
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf), mock.patch.object(
                hook, "handle_claude_payload", side_effect=RuntimeError("boom")
            ):
                self.assertEqual(hook.run_hook(argv, stdin_text=raw), 0)
            resp = json.loads(buf.getvalue())
            self.assertIn(want_key, resp)

        # Event logging error inside _record_findings is swallowed and logged
        with mock.patch.object(store, "append_event", side_effect=OSError("disk")):
            hook.handle_claude_payload(
                {"hook_event_name": "UserPromptSubmit", "prompt": "AKIAIOSFODNN7EXAMPLE"}
            )
        # Summary truncates >5 findings and dedupes repeated identical findings
        six = "\n".join([f"AKIAIOSFODNN7EXAMPL{i}" for i in range(6)] + ["AKIAIOSFODNN7EXAMPL0"])
        r_many = hook.handle_claude_payload({"hook_event_name": "UserPromptSubmit", "prompt": six})
        assert r_many is not None
        self.assertIn("+1 more", r_many["reason"])
        # File tool without path key -> None
        self.assertIsNone(
            hook.handle_claude_payload({"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {}})
        )


if __name__ == "__main__":
    unittest.main()
