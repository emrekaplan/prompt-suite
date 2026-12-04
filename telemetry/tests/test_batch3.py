import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import recording_on  # noqa: F401  (recording on for hook tests)

from prompt_telemetry import cli, db, redact

POSIX = os.name != "nt"

ROOT = Path(__file__).resolve().parent.parent


class HomeTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {"PROMPT_TELEMETRY_HOME": str(self.tmp / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("PROMPT_TELEMETRY_CAPTURE", None)


class RedactionTests(unittest.TestCase):
    def test_new_secret_shapes_and_quoted_values(self):
        samples = {
            "AIza" + "a" * 35: "AIza",
            "xoxb-1234567890-abcdef": "xoxb-",
            "npm_" + "a" * 36: "npm_",
            "sk_live_" + "a" * 20: "sk_live_",
            "glpat-" + "a" * 20: "glpat-",
        }
        for secret, marker in samples.items():
            self.assertNotIn(marker, redact.redact(f"use {secret} now"))
        out = redact.redact('password: "correct horse battery" next')
        self.assertNotIn("horse", out)
        self.assertNotIn("battery", out)
        self.assertIn("next", out)
        self.assertNotIn("staple", redact.redact("pwd='correct staple' ok"))
        self.assertNotIn("unterminated", redact.redact('token="unterminated value'))

    def test_ordinary_text_is_untouched(self):
        self.assertEqual(redact.redact("fix the token counter in report.py"), "fix the token counter in report.py")


class HashTests(HomeTestCase):
    def test_hash_is_keyed_stable_and_per_install(self):
        h = redact.sha256("hello")
        self.assertEqual(h, redact.sha256("hello"))
        self.assertNotEqual(h, redact.sha256("hello!"))
        import hashlib
        self.assertNotEqual(h, hashlib.sha256(b"hello").hexdigest())
        os.environ["PROMPT_TELEMETRY_HOME"] = str(self.tmp / "other")
        self.assertNotEqual(h, redact.sha256("hello"))
        self.assertIsNone(redact.sha256(None))

    def test_unwritable_home_falls_back_to_plain_sha256(self):
        with mock.patch.object(db, "hash_salt", return_value=None):
            import hashlib
            self.assertEqual(redact.sha256("hello"), hashlib.sha256(b"hello").hexdigest())


class PermissionTests(HomeTestCase):
    def test_import_does_not_change_process_umask(self):
        code = (f"import os, sys; sys.path.insert(0, {str(ROOT)!r}); "
                "before = os.umask(0o022); os.umask(before); import prompt_telemetry.db; "
                "after = os.umask(0o022); os.umask(after); print(before, after)")
        out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(out[0], out[1])

    def test_files_are_owner_only_even_with_permissive_umask(self):
        old = os.umask(0o022)
        try:
            conn = db.connect()
            conn.execute("CREATE TABLE IF NOT EXISTS t (x)")
            conn.execute("INSERT INTO t VALUES (1)")  # creates the -wal file
            db.log_error("boom")
            db.hash_salt()
            conn.close()
        finally:
            os.umask(old)
        home = Path(db.home())
        found = [p for p in home.iterdir() if p.is_file()]
        self.assertTrue({"errors.log", "hash_salt", "prompt_telemetry.db"} <= {p.name for p in found})
        for p in found:
            if POSIX:  # Windows has no POSIX modes; ACLs on the profile folder keep files private
                self.assertEqual(p.stat().st_mode & 0o077, 0, p.name)


class SessionEndTests(HomeTestCase):
    def run_hook(self, payload):
        from prompt_telemetry import hook
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(payload))):
            hook.run(["claude"])

    def test_session_end_marks_open_prompts_and_a_late_stop_still_finishes_them(self):
        tp = self.tmp / "t.jsonl"
        base = {"session_id": "s1", "transcript_path": str(tp), "cwd": str(self.tmp)}
        self.run_hook({**base, "hook_event_name": "UserPromptSubmit", "prompt_id": "p1", "prompt": "hi"})
        self.run_hook({**base, "hook_event_name": "SessionEnd", "reason": "exit"})
        conn = db.connect()
        try:
            self.assertEqual(conn.execute("SELECT status FROM prompts").fetchone()[0], "session_ended")
            self.assertIsNotNone(conn.execute("SELECT ended_at FROM sessions").fetchone()[0])
        finally:
            conn.close()
        tp.write_text(json.dumps({
            "type": "assistant", "sessionId": "s1", "requestId": "r", "timestamp": db.now_iso(),
            "message": {"id": "m", "model": "claude-opus-5", "content": [],
                        "usage": {"input_tokens": 1, "output_tokens": 2}}}) + "\n")
        self.run_hook({**base, "hook_event_name": "Stop", "prompt_id": "p1"})
        conn = db.connect()
        try:
            self.assertEqual(conn.execute("SELECT status, output_tokens FROM prompts").fetchone(), ("done", 2))
        finally:
            conn.close()


class CliTests(unittest.TestCase):
    def test_stats_rejects_non_positive_days(self):
        for bad in ("0", "-3"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                cli.main(["stats", "--days", bad])
            self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
