"""Transcript paths from hook payloads are confined; purge refuses broad folders."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_telemetry import claude, cli


class TranscriptConfinement(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()

    def test_rejects_non_jsonl_missing_suffix_and_outside_paths(self) -> None:
        self.assertFalse(claude._transcript_allowed("/etc/passwd"))
        self.assertFalse(claude._transcript_allowed(str(self.tmp / "notes.txt")))
        self.assertFalse(claude._transcript_allowed(None))
        self.assertFalse(claude._transcript_allowed(12))

    def test_accepts_jsonl_in_temp_dir_and_claude_config(self) -> None:
        f = self.tmp / "t.jsonl"
        f.write_text("{}\n", encoding="utf-8")
        self.assertTrue(claude._transcript_allowed(str(f)))
        cfg = self.tmp / "claude"
        cfg.mkdir()
        g = cfg / "s.jsonl"
        g.write_text("{}\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(cfg)}):
            self.assertTrue(claude._transcript_allowed(str(g)))

    def test_rejects_symlink_to_a_sensitive_file(self) -> None:
        # Mocked rather than created: Windows runners often cannot make symlinks, and a skip
        # would leave a branch uncovered on that platform.
        target = self.tmp / "secret.jsonl"
        target.write_text("{}\n", encoding="utf-8")
        with mock.patch.object(claude.os.path, "islink", return_value=True):
            self.assertFalse(claude._transcript_allowed(str(target)))

    def test_handle_hook_never_reads_a_refused_path(self) -> None:
        with mock.patch.object(claude, "_on_stop", side_effect=AssertionError("must not ingest")), \
                mock.patch.object(claude.db, "log_error") as log:
            claude.handle_hook({"session_id": "s", "hook_event_name": "Stop",
                                "transcript_path": "/etc/passwd"})
        log.assert_called_once()
        self.assertIn("refused transcript_path", log.call_args.args[0])


class PurgeGuard(unittest.TestCase):
    def test_refuses_home_root_and_temp_root(self) -> None:
        self.assertIsNotNone(cli._unsafe_purge_home(str(Path.home())))
        self.assertIsNotNone(cli._unsafe_purge_home(os.path.abspath(os.sep)))
        self.assertIsNotNone(cli._unsafe_purge_home(tempfile.gettempdir()))

    def test_refuses_a_symlinked_home_folder(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.object(Path, "is_symlink", return_value=True):
            self.assertIn("symlink", cli._unsafe_purge_home(td))

    def test_allows_a_dedicated_subfolder(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sub = Path(td) / "promptsuite-telemetry"
            sub.mkdir()
            self.assertIsNone(cli._unsafe_purge_home(str(sub)))
