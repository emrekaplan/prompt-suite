"""Tests for command runner and Claude Code / Copilot CLI hook handlers."""

from __future__ import annotations

import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from promptsuite_compact import clipboard, config, hook, runner, store
from promptsuite_compact.launcher import module_argv

W = shlex.join(module_argv("promptsuite_compact", "run", "--"))  # what the hook writes (no exe)


class TestRunnerAndHooks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(
            os.environ,
            {
                "PROMPTSUITE_COMPACT_HOME": os.path.join(self.tmp.name, "data"),
                "PROMPTSUITE_COMPACT": "",
                "PROMPTSUITE_COMPACT_GUARD": "",
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_runner_success_failure_raw_and_errors(self) -> None:
        # Missing command
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(runner.run_command([]), 2)

        # Missing binary (normal & raw)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(runner.run_command(["definitely_not_a_real_cmd_xyz"]), 127)
            self.assertEqual(runner.run_command(["definitely_not_a_real_cmd_xyz"], raw=True), 127)

        # Passing command writes nothing to failure raw cache
        out = io.StringIO()
        with redirect_stdout(out):
            rc = runner.run_command([sys.executable, "-c", "for _ in range(5): print('same')"])
        self.assertEqual(rc, 0)
        self.assertIn("same  (x5)", out.getvalue())
        self.assertEqual(store.list_raw_failures(), [])
        self.assertEqual(store.fetch_stats()["runs"], 1)

        # Failing command preserves exit code and caches raw output
        out2 = io.StringIO()
        with redirect_stdout(out2):
            rc2 = runner.run_command(
                [sys.executable, "-c", "import sys; [print('err line') for _ in range(6)]; sys.exit(4)"]
            )
        self.assertEqual(rc2, 4)
        self.assertIn("promptsuite_compact raw ", out2.getvalue())
        self.assertEqual(len(store.list_raw_failures()), 1)

        # Failing command without trailing newline still formats recovery hint cleanly
        out3 = io.StringIO()
        with redirect_stdout(out3):
            rc3 = runner.run_command(
                [sys.executable, "-c", "import sys; sys.stdout.write('\\x1b[31merr\\x1b[0m'); sys.exit(2)"]
            )
        self.assertEqual(rc3, 2)
        self.assertIn("err\n[compacted", out3.getvalue())

        # Raw passthrough mode
        rc4 = runner.run_command([sys.executable, "-c", "import sys; sys.exit(0)"], raw=True)
        self.assertEqual(rc4, 0)

        # Stats failure does not break command execution
        with mock.patch.object(store, "record_event", side_effect=RuntimeError("db locked")):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(runner.run_command([sys.executable, "-c", "print('ok')"]), 0)

    def test_claude_pretooluse_hook(self) -> None:
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "pytest -q"},
            "cwd": self.tmp.name,
        }
        # Disabled by default
        self.assertIsNone(hook.handle_claude_payload(payload))

        cfg = config.default_config()
        cfg["enabled"] = True
        config.save_config(cfg)

        resp = hook.handle_claude_payload(payload)
        assert resp is not None
        self.assertEqual(resp["hookSpecificOutput"]["updatedInput"]["command"], W + " pytest -q")
        self.assertNotIn("permissionDecision", resp["hookSpecificOutput"])

        # Non-Bash, bad input, unknown command, unknown event all pass through
        self.assertIsNone(hook.handle_claude_payload({**payload, "tool_name": "Read"}))
        self.assertIsNone(hook.handle_claude_payload({**payload, "tool_input": "bad"}))
        self.assertIsNone(hook.handle_claude_payload({**payload, "tool_input": {"command": 123}}))
        self.assertIsNone(hook.handle_claude_payload({**payload, "tool_input": {"command": "echo hi"}}))
        self.assertIsNone(hook.handle_claude_payload({"hook_event_name": "Stop"}))

    def test_copilot_pretooluse_hook(self) -> None:
        cfg = config.default_config()
        cfg["enabled"] = True
        config.save_config(cfg)

        # Dict toolArgs
        resp = hook.handle_copilot_payload(
            {"toolName": "bash", "toolArgs": {"command": "git status"}, "cwd": self.tmp.name},
            event_name="preToolUse",
        )
        assert resp is not None
        self.assertEqual(resp["modifiedArgs"]["command"], W + " git status")

        # JSON-string toolArgs
        resp_str = hook.handle_copilot_payload(
            {"toolName": "shell", "toolArgs": json.dumps({"command": "rg foo src/"}), "cwd": self.tmp.name},
            event_name="preToolUse",
        )
        assert resp_str is not None
        self.assertEqual(json.loads(resp_str["modifiedArgs"])["command"], W + " rg foo src/")

        # Edge cases
        self.assertIsNone(hook.handle_copilot_payload({"toolName": "read"}, event_name="preToolUse"))
        self.assertIsNone(hook.handle_copilot_payload({"toolName": "bash", "toolArgs": "{bad"}, event_name="preToolUse"))
        self.assertIsNone(hook.handle_copilot_payload({"toolName": "bash", "toolArgs": "[]"}, event_name="preToolUse"))
        self.assertIsNone(hook.handle_copilot_payload({"toolName": "bash", "toolArgs": 42}, event_name="preToolUse"))
        self.assertIsNone(hook.handle_copilot_payload({"toolName": "bash", "toolArgs": {}}, event_name="preToolUse"))
        self.assertIsNone(
            hook.handle_copilot_payload({"toolName": "bash", "toolArgs": {"command": "echo hi"}}, event_name="preToolUse")
        )
        self.assertIsNone(hook.handle_copilot_payload({"event": "sessionEnd"}))

        cfg["enabled"] = False
        config.save_config(cfg)
        self.assertIsNone(
            hook.handle_copilot_payload({"toolName": "bash", "toolArgs": {"command": "git status"}}, event_name="preToolUse")
        )

    def test_guardrail_claude_and_copilot_with_retry_bypass(self) -> None:
        big_prompt = "Hi there, could you please inspect:\n\n" + "\n".join(
            [f"2026-12-09T10:00:0{i % 10}Z INFO duplicate log message line" for i in range(40)]
        )
        # Off by default
        self.assertIsNone(
            hook.handle_claude_payload({"hook_event_name": "UserPromptSubmit", "prompt": big_prompt})
        )

        cfg = config.default_config()
        cfg["guard"] = {"enabled": True, "max_tokens": 50, "copy": True, "preset": "balanced"}
        config.save_config(cfg)

        # Below threshold passes
        self.assertIsNone(
            hook.handle_claude_payload({"hook_event_name": "UserPromptSubmit", "prompt": "short prompt"})
        )
        self.assertIsNone(
            hook.handle_claude_payload({"hook_event_name": "UserPromptSubmit", "prompt": ""})
        )

        # First submit blocks and copies to clipboard
        with mock.patch.object(clipboard, "write_clipboard") as m_copy:
            res = hook.handle_claude_payload(
                {"hook_event_name": "UserPromptSubmit", "prompt": big_prompt, "cwd": self.tmp.name}
            )
            assert res is not None
            self.assertEqual(res["decision"], "block")
            self.assertIn("copied to clipboard", res["reason"])
            m_copy.assert_called_once()

        # Immediate retry of exact same prompt auto-allows (bypass)
        self.assertIsNone(
            hook.handle_claude_payload(
                {"hook_event_name": "UserPromptSubmit", "prompt": big_prompt, "cwd": self.tmp.name}
            )
        )

        # Copilot userPromptSubmitted when clipboard unavailable still succeeds cleanly
        with mock.patch.object(clipboard, "write_clipboard", side_effect=clipboard.ClipboardError("none")):
            cop = hook.handle_copilot_payload(
                {"prompt": big_prompt, "cwd": self.tmp.name},
                event_name="userPromptSubmitted",
            )
            assert cop is not None
            self.assertEqual(cop["permissionDecision"], "deny")
            self.assertIn("saved to", cop["permissionDecisionReason"])

        # Copilot empty and below-threshold prompts pass; guard stats error fails open
        self.assertIsNone(hook.handle_copilot_payload({"prompt": ""}, event_name="userPromptSubmitted"))
        self.assertIsNone(hook.handle_copilot_payload({"prompt": "short"}, event_name="userPromptSubmitted"))
        with mock.patch.object(clipboard, "write_clipboard"), mock.patch.object(
            store, "record_event", side_effect=RuntimeError("db err")
        ):
            res_err = hook.handle_claude_payload(
                {"hook_event_name": "UserPromptSubmit", "prompt": big_prompt + "!", "cwd": self.tmp.name}
            )
            self.assertIsNotNone(res_err)

        # Env bypass skips guard
        with mock.patch.dict(os.environ, {"PROMPTSUITE_COMPACT_GUARD": "0"}):
            self.assertIsNone(
                hook.handle_claude_payload({"hook_event_name": "UserPromptSubmit", "prompt": big_prompt})
            )

        # Incompressible prompt passes through without blocking
        incomp = "x" * 300
        self.assertIsNone(
            hook.handle_claude_payload({"hook_event_name": "UserPromptSubmit", "prompt": incomp})
        )

        # Oversized paste with secrets/PII skips guard so raw secrets are not saved or copied
        secret_big = big_prompt + "\nAKIAIOSFODNN7EXAMPLE\n"
        config.guard_output_path().unlink(missing_ok=True)
        with mock.patch.object(clipboard, "write_clipboard") as m_copy_sec:
            self.assertIsNone(
                hook.handle_claude_payload(
                    {"hook_event_name": "UserPromptSubmit", "prompt": secret_big, "cwd": self.tmp.name}
                )
            )
            m_copy_sec.assert_not_called()
            self.assertFalse(config.guard_output_path().exists())

    def test_run_hook_entrypoint_fail_open(self) -> None:
        cfg = config.default_config()
        cfg["enabled"] = True
        config.save_config(cfg)

        out = io.StringIO()
        with redirect_stdout(out):
            rc = hook.run_hook(
                ["claude"],
                stdin_text=json.dumps(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "Bash",
                        "tool_input": {"command": "pytest"},
                    }
                ),
            )
        self.assertEqual(rc, 0)
        self.assertIn(W + " pytest", json.loads(out.getvalue())["hookSpecificOutput"]["updatedInput"]["command"])

        out2 = io.StringIO()
        with redirect_stdout(out2):
            rc2 = hook.run_hook(
                ["copilot", "preToolUse"],
                stdin_text=json.dumps({"toolName": "bash", "toolArgs": {"command": "git status"}}),
            )
        self.assertEqual(rc2, 0)
        self.assertIn(W + " git status", json.loads(out2.getvalue())["modifiedArgs"]["command"])

        # Copilot powershell is not rewritten (only POSIX bash/shell tools)
        self.assertIsNone(
            hook.handle_copilot_payload(
                {"toolName": "powershell", "toolArgs": {"command": "pytest -q"}},
                event_name="preToolUse",
            )
        )

        # Empty, invalid JSON, non-dict JSON, unknown client all fail open (exit 0)
        self.assertEqual(hook.run_hook(["claude"], stdin_text=""), 0)
        self.assertEqual(hook.run_hook(["claude"], stdin_text="{bad"), 0)
        self.assertEqual(hook.run_hook(["claude"], stdin_text="[]"), 0)
        self.assertEqual(hook.run_hook(["other"], stdin_text="{}"), 0)


if __name__ == "__main__":
    unittest.main()
