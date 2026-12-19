"""Phase 3 and 4 hardening: workspace confinement (F-03), bounded transcript reads (F-04), 0600 files (F-07)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_flightlog import config, gitinfo, hook, ledger


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


class WorkspaceConfinementTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        self.outside = self.root / "outside.txt"
        self.outside.write_text("secret\n", encoding="utf-8")

    def test_relative_and_absolute_inside_repo_are_hashed(self) -> None:
        rel = gitinfo.hash_workspace_file("app.py", str(self.repo))
        self.assertIsNone(rel.get("outside_workspace"))
        self.assertTrue(rel["exists"])
        self.assertIsNotNone(rel["sha256"])
        absolute = gitinfo.hash_workspace_file(str(self.repo / "app.py"), str(self.repo))
        self.assertEqual(absolute["sha256"], rel["sha256"])

    def test_outside_paths_are_not_probed(self) -> None:
        cases = [
            ("../outside.txt", str(self.repo)),
            (str(self.outside), str(self.repo)),
            ("app.py", None),
        ]
        for path, cwd in cases:
            with self.subTest(path=path, cwd=cwd):
                with mock.patch("promptsuite_flightlog.redact.sha256_file") as probe:
                    result = gitinfo.hash_workspace_file(path, cwd)
                probe.assert_not_called()
                self.assertEqual(
                    result,
                    {
                        "path": result["path"],
                        "exists": None,
                        "size": None,
                        "sha256": None,
                        "outside_workspace": True,
                    },
                )

    def test_symlink_inside_repo_pointing_outside_is_refused(self) -> None:
        link = self.repo / "link.txt"
        try:
            os.symlink(self.outside, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not available")
        result = gitinfo.hash_workspace_file("link.txt", str(self.repo))
        self.assertIs(result["outside_workspace"], True)
        self.assertIsNone(result["sha256"])

    def test_non_git_directory_uses_cwd_as_boundary(self) -> None:
        plain = self.root / "plain"
        plain.mkdir()
        (plain / "a.txt").write_text("a", encoding="utf-8")
        self.assertIsNotNone(gitinfo.hash_workspace_file("a.txt", str(plain))["sha256"])
        self.assertIs(gitinfo.hash_workspace_file("../outside.txt", str(plain))["outside_workspace"], True)


class HookOutsideWorkspaceTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        self.outside = self.root / "outside.txt"
        self.outside.write_text("before\n", encoding="utf-8")
        patches = [
            mock.patch("promptsuite_flightlog.hook._flush_pending_gap"),
            mock.patch("promptsuite_flightlog.config.get_salt", return_value=b"salt"),
            mock.patch("promptsuite_flightlog.config.preset_limits", return_value={"max_payload_bytes": 100000}),
            mock.patch("promptsuite_flightlog.hook._stash_before_hash"),
            mock.patch("promptsuite_flightlog.hook._pop_before_hash", return_value=None),
            mock.patch("promptsuite_flightlog.ledger.append_event"),
        ]
        self.mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.stash, self.pop, self.append = self.mocks[3], self.mocks[4], self.mocks[5]

    def _event(self, event: str, tool_input: dict) -> None:
        hook._handle_event(
            client="claude-code",
            event=event,
            flight_id="f1",
            cwd=str(self.repo),
            payload={"tool_use_id": "t1", "tool_name": "Write", "tool_input": tool_input},
            cfg=config.load_config(),
        )

    def test_write_outside_workspace_records_flag_and_no_hashes(self) -> None:
        self._event("PreToolUse", {"file_path": str(self.outside)})
        self.stash.assert_not_called()
        pre = self.append.call_args.kwargs["payload"]
        self.assertTrue(pre["outside_workspace"])
        self.assertNotIn("before_sha256", pre)
        self.assertNotIn("size", pre)

        self.append.reset_mock()
        self._event("PostToolUse", {"file_path": str(self.outside)})
        post = self.append.call_args.kwargs["payload"]
        self.assertNotIn("before_sha256", post)
        self.assertNotIn("after_sha256", post)


class TranscriptChunkTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state: dict = {"transcript_offsets": {}}
        patches = [
            mock.patch("promptsuite_flightlog.hook._load_state", side_effect=lambda: self.state),
            mock.patch("promptsuite_flightlog.hook._save_state"),
            mock.patch("promptsuite_flightlog.hook._state_lock_path", return_value=self.root / "lock"),
            mock.patch("promptsuite_flightlog.filelock.locked"),
            mock.patch("promptsuite_flightlog.config.preset_limits", return_value={"max_payload_bytes": 100000}),
            mock.patch("promptsuite_flightlog.config.get_salt", return_value=b"salt"),
            mock.patch("promptsuite_flightlog.ledger.append_event"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _assistant(self, n: int) -> str:
        return json.dumps({"type": "assistant", "message": {"model": "m", "content": [{"type": "text", "text": f"t{n}"}], "usage": {}}}) + "\n"

    def _consume(self, path: Path) -> None:
        hook._consume_claude_transcript(str(path), flight_id="f1", repo_meta={"repo": None, "branch": None}, cfg=config.load_config())

    def test_large_transcript_is_read_in_whole_lines_without_drops(self) -> None:
        tp = self.root / "t.jsonl"
        lines = [self._assistant(i) for i in range(3)]
        tp.write_text("".join(lines), encoding="utf-8")
        size = sum(len(x) for x in lines)
        with mock.patch.object(hook, "_MAX_TRANSCRIPT_CHUNK_BYTES", size // 2 + 1), mock.patch(
            "promptsuite_flightlog.ledger.append_event"
        ) as append:
            for _ in range(4):
                self._consume(tp)
        self.assertEqual(append.call_count, 3)
        self.assertEqual(self.state["transcript_offsets"][str(tp)], size)

    def test_oversized_line_is_skipped_without_stalling(self) -> None:
        tp = self.root / "big.jsonl"
        big = json.dumps({"type": "user", "pad": "x" * 300}) + "\n"
        tp.write_text(big + self._assistant(9), encoding="utf-8")
        with mock.patch.object(hook, "_MAX_TRANSCRIPT_CHUNK_BYTES", 128), mock.patch(
            "promptsuite_flightlog.ledger.append_event"
        ) as append:
            for _ in range(10):
                self._consume(tp)
        self.assertLessEqual(self.state["transcript_offsets"][str(tp)], tp.stat().st_size)
        self.assertEqual(self.state["transcript_offsets"][str(tp)], tp.stat().st_size)
        self.assertEqual(append.call_count, 1)


@unittest.skipIf(sys.platform == "win32", "POSIX file modes only")
class PrivateFileModeTests(unittest.TestCase):
    def test_new_ledger_database_is_created_private(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "ledger.db"
        conn = ledger._open_rw_db(db)
        conn.close()
        self.assertEqual(stat.S_IMODE(db.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
