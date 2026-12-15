"""Swallowed hook/runner failures are logged to a bounded errors.log without changing behavior."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from promptsuite_compact import cli, config, hook, runner, store


class ErrorLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(
            os.environ,
            {"PROMPTSUITE_COMPACT_HOME": os.path.join(self.tmp.name, "data"), "PROMPTSUITE_COMPACT": "", "PROMPTSUITE_COMPACT_GUARD": ""},
            clear=False,
        )
        env.start()
        self.addCleanup(env.stop)

    def test_runner_stats_failure_is_logged_and_output_unchanged(self) -> None:
        out = io.StringIO()
        with mock.patch.object(store, "record_result", side_effect=RuntimeError("secret detail")):
            with redirect_stdout(out):
                rc = runner.run_command([sys.executable, "-c", "print('ok')"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), "ok\n")
        errors = store.read_recent_errors()
        self.assertEqual(len(errors), 1)
        self.assertIn("runner:stats: RuntimeError", errors[0])
        self.assertNotIn("secret detail", errors[0])

    def test_guard_stats_failure_is_logged_and_block_unchanged(self) -> None:
        cfg = config.default_config()
        cfg["guard"] = {"enabled": True, "max_tokens": 50, "copy": False, "preset": "balanced"}
        config.save_config(cfg)
        prompt = "inspect:\n" + "\n".join(f"2026-12-09T10:00:0{i % 10}Z INFO duplicate log line" for i in range(40))
        payload = {"hook_event_name": "UserPromptSubmit", "prompt": prompt, "cwd": self.tmp.name}
        baseline = hook.handle_claude_payload(payload)
        assert baseline is not None
        store.check_and_clear_guard_retry(prompt)  # reset retry state so the next call blocks again
        with mock.patch.object(store, "record_result", side_effect=OSError("disk full")):
            res = hook.handle_claude_payload(payload)
        assert res is not None
        self.assertEqual(res["decision"], "block")
        self.assertEqual(res["reason"], baseline["reason"])
        self.assertIn("hook:guard-stats: OSError", store.read_recent_errors()[0])

    def test_hook_crash_still_exits_zero_with_no_output_and_is_logged(self) -> None:
        out = io.StringIO()
        with mock.patch.object(hook, "handle_claude_payload", side_effect=ValueError("boom")):
            with redirect_stdout(out):
                rc = hook.run_hook(["claude"], stdin_text=json.dumps({"hook_event_name": "PreToolUse"}))
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("hook: ValueError", store.read_recent_errors()[0])

    def test_logging_failure_never_raises(self) -> None:
        with mock.patch("promptsuite_compact.boundedlog.append_line", side_effect=OSError("ro fs")):
            store.log_error("x", RuntimeError("y"))
        self.assertEqual(store.read_recent_errors(), [])

    def test_doctor_reports_recent_errors(self) -> None:
        store.log_error("hook", RuntimeError("x"))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            cli._cmd_doctor()
        self.assertIn("recent hook error", out.getvalue())
        self.assertTrue(Path(config.errors_log_path()).exists())


if __name__ == "__main__":
    unittest.main()
