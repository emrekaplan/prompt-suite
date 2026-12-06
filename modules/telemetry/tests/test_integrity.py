"""Prompt hash chain, verify, and external anchors."""
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import recording_on  # noqa: F401
from test_manage import DataCase

from prompt_telemetry import cli, db, integrity, manage


class IntegrityTests(DataCase):
    def seed(self, n=3):
        for i in range(n):
            self.prompt(f"p{i}", f"2026-01-0{i + 1}T00:00:00.000Z", preview=f"text {i}")
        self.conn.commit()

    def cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_canonical_form_is_unambiguous(self):
        self.assertNotEqual(integrity.record_hash(("ab", "c")), integrity.record_hash(("a", "bc")))
        self.assertNotEqual(integrity.record_hash(("a", None)), integrity.record_hash(("a", "")))

    def test_seal_is_incremental_and_idempotent(self):
        self.seed()
        self.assertEqual(integrity.seal(self.conn), 3)
        self.assertEqual(integrity.seal(self.conn), 0)
        h1 = integrity.head(self.conn)
        self.prompt("p9", "2026-02-01T00:00:00.000Z")
        self.assertEqual(integrity.seal(self.conn), 1)
        self.assertEqual(integrity.head(self.conn)[0], 4)
        self.assertNotEqual(integrity.head(self.conn)[1], h1[1])

    def test_untouched_chain_verifies(self):
        self.seed()
        integrity.seal(self.conn)
        r = integrity.verify(self.conn)
        self.assertTrue(r["ok"])
        self.assertEqual((r["sealed"], r["unsealed"], r["missing"]), (3, 0, 0))

    def test_later_status_and_token_updates_do_not_break_the_chain(self):
        self.seed()
        integrity.seal(self.conn)
        self.conn.execute("UPDATE prompts SET status='aborted', input_tokens=99, model='m', ended_at='x'")
        self.assertTrue(integrity.verify(self.conn)["ok"])

    def test_edited_prompt_or_user_is_detected(self):
        for sql in ("UPDATE prompts SET prompt_preview='forged' WHERE prompt_id='p1'",
                    "UPDATE prompts SET prompt_sha256='00' WHERE prompt_id='p1'",
                    "UPDATE prompts SET started_at='2020-01-01T00:00:00.000Z' WHERE prompt_id='p1'",
                    "UPDATE sessions SET username='mallory'"):
            with self.subTest(sql=sql):
                self.seed()
                integrity.seal(self.conn)
                self.conn.execute(sql)
                r = integrity.verify(self.conn)
                self.assertFalse(r["ok"])
                self.assertIn("changed", r["problems"][0])
                self.conn.execute("DELETE FROM integrity_log")
                self.conn.execute("DELETE FROM prompts")
                self.conn.execute("DELETE FROM sessions")

    def test_edited_or_removed_log_rows_break_the_chain(self):
        self.seed()
        integrity.seal(self.conn)
        self.conn.execute("DELETE FROM integrity_log WHERE seq=2")
        self.assertIn("chain broken", integrity.verify(self.conn)["problems"][0])

    def test_deleted_prompt_is_counted_as_missing(self):
        self.seed()
        integrity.seal(self.conn)
        self.conn.execute("DELETE FROM prompts WHERE prompt_id='p1'")
        r = integrity.verify(self.conn)
        self.assertTrue(r["ok"])
        self.assertEqual(r["missing"], 1)

    def test_rows_recorded_before_sealing_are_reported_not_certified(self):
        self.seed()
        r = integrity.verify(self.conn)
        self.assertEqual((r["sealed"], r["unsealed"]), (0, 3))

    def test_copilot_hook_rows_seal_at_once_and_open_traces_wait(self):
        self.prompt("cph:s:1", "2026-01-01T00:00:00.000Z", client="copilot-cli")
        self.prompt("t1", "2026-01-01T00:00:00.000Z", client="copilot-cli")
        self.conn.execute("UPDATE prompts SET status='open' WHERE prompt_id='t1'")
        self.assertEqual(integrity.seal(self.conn), 1)
        self.conn.execute("UPDATE prompts SET status='done' WHERE prompt_id='t1'")
        self.assertEqual(integrity.seal(self.conn), 1)
        self.conn.execute("DELETE FROM prompts WHERE prompt_id='cph:s:1'")  # merged into the trace row
        r = integrity.verify(self.conn)
        self.assertEqual((r["ok"], r["missing"]), (True, 1))

    def test_anchor_detects_rewritten_history_and_truncation(self):
        self.seed()
        anchor = str(self.tmp / "ext" / "anchors.jsonl")
        integrity.set_anchor(file=anchor)
        entry, written = integrity.write_anchor(self.conn)
        self.assertEqual((entry["seq"], written), (3, [anchor]))
        self.assertEqual(integrity.write_anchor(self.conn)[1], [])  # unchanged head: no duplicate line
        anchors = integrity.read_anchors(anchor)
        self.assertTrue(integrity.verify(self.conn, anchors)["ok"])
        # An attacker edits a prompt and recomputes the whole chain: only the anchor still disagrees.
        self.conn.execute("UPDATE prompts SET prompt_preview='forged' WHERE prompt_id='p0'")
        self.conn.execute("DELETE FROM integrity_log")
        self.conn.execute("DELETE FROM sqlite_sequence WHERE name='integrity_log'")
        integrity.seal(self.conn)
        self.assertTrue(integrity.verify(self.conn)["ok"])
        self.assertIn("rewritten", integrity.verify(self.conn, anchors)["problems"][0])
        self.conn.execute("DELETE FROM integrity_log WHERE seq > 1")
        self.assertIn("truncated", integrity.verify(self.conn, anchors)["problems"][0])

    def test_cli_verify_anchor_and_export(self):
        self.seed()
        self.conn.commit()
        rc, _, err = self.cli(["anchor"])
        self.assertEqual(rc, 2)
        self.assertIn("anchor set", err)
        self.assertEqual(self.cli(["anchor", "set", "--file", str(self.tmp / "a.jsonl")])[0], 0)
        rc, out, _ = self.cli(["anchor"])
        self.assertEqual(rc, 0)
        self.assertIn("anchored #3", out)
        rc, out, _ = self.cli(["verify"])
        self.assertEqual(rc, 0)
        self.assertIn("OK: chain intact", out)
        rc, out, _ = self.cli(["export", "--format", "json"])
        self.assertIn("chain_hash", json.loads(out)[0])
        db.connect().execute("UPDATE prompts SET prompt_preview='x' WHERE prompt_id='p0'").connection.commit()
        rc, out, _ = self.cli(["verify"])
        self.assertEqual(rc, 1)
        self.assertIn("MISMATCH", out)
        self.assertEqual(self.cli(["anchor", "clear"])[0], 0)

    def test_hook_seals_and_anchors_at_session_end(self):
        from prompt_telemetry import hook
        anchor = str(self.tmp / "a.jsonl")
        integrity.set_anchor(file=anchor)
        base = {"session_id": "s9", "transcript_path": str(self.tmp / "t.jsonl"), "cwd": str(self.tmp)}
        for ev in ({"hook_event_name": "UserPromptSubmit", "prompt_id": "h1", "prompt": "hi"},
                   {"hook_event_name": "SessionEnd", "reason": "exit"}):
            with mock.patch("sys.stdin", io.StringIO(json.dumps({**base, **ev}))):
                hook.run(["claude"])
        conn = db.connect()
        try:
            self.assertEqual(integrity.head(conn)[0], 1)
        finally:
            conn.close()
        self.assertEqual(len(integrity.read_anchors(anchor)), 1)

    def test_git_destination_commits_in_background(self):
        self.seed()
        repo = self.tmp / "repo"
        repo.mkdir()
        integrity.set_anchor(git=str(repo))
        with mock.patch("subprocess.Popen") as popen:
            entry, written = integrity.write_anchor(self.conn)
        self.assertEqual(written, [os.path.join(str(repo), integrity.ANCHOR_NAME)])
        self.assertIn("git", popen.call_args[0][0])
        self.assertTrue(manage and entry)
