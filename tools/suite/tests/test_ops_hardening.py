"""Hardening tests for ops: atomic replace, rollback, containment, and the ops lock."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prompt_suite import ops, paths, sources


class TestReplaceDirRollback(unittest.TestCase):
    def test_failed_swap_keeps_previous_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            target = root / "claude"
            target.mkdir()
            (target / "old.txt").write_text("old", encoding="utf-8")
            tmp = root / ".tmp-claude"
            tmp.mkdir()
            (tmp / "new.txt").write_text("new", encoding="utf-8")
            real_replace = os.replace

            def flaky(src: object, dst: object) -> None:
                if Path(str(src)) == tmp:
                    raise OSError("boom")
                real_replace(src, dst)  # type: ignore[arg-type]

            with mock.patch("prompt_suite.sources.os.replace", side_effect=flaky):
                with self.assertRaises(OSError):
                    sources._replace_dir(tmp, target)
            self.assertEqual((target / "old.txt").read_text(encoding="utf-8"), "old")
            self.assertFalse((root / "claude.old").exists())

    def test_successful_swap_removes_backup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            target = root / "claude"
            target.mkdir()
            (target / "old.txt").write_text("old", encoding="utf-8")
            tmp = root / ".tmp-claude"
            tmp.mkdir()
            (tmp / "new.txt").write_text("new", encoding="utf-8")
            sources._replace_dir(tmp, target)
            self.assertTrue((target / "new.txt").exists())
            self.assertFalse((target / "old.txt").exists())
            self.assertFalse((root / "claude.old").exists())


class TestOpsLock(unittest.TestCase):
    def _env(self, root: Path) -> mock._patch_dict:  # type: ignore[type-arg]
        return mock.patch.dict(os.environ, {"PROMPT_SUITE_HOME": str(root / "suite")})

    def test_busy_when_lock_held_by_live_process(self) -> None:
        with tempfile.TemporaryDirectory() as td, self._env(Path(td)):
            lock = paths.suite_home() / "ops.lock"
            lock.parent.mkdir(parents=True)
            lock.write_text(str(os.getpid()), encoding="utf-8")
            rc, data = ops.run_toggle([], enable=True)
            self.assertEqual(rc, 1)
            self.assertIn("another prompt-suite operation", data["error"])
            self.assertTrue(lock.exists())

    def test_stale_lock_is_reclaimed_and_released(self) -> None:
        with tempfile.TemporaryDirectory() as td, self._env(Path(td)):
            lock = paths.suite_home() / "ops.lock"
            lock.parent.mkdir(parents=True)
            lock.write_text("999999999", encoding="utf-8")
            old = lock.stat().st_mtime - ops._LOCK_STALE_SECONDS - 5  # Windows detects staleness by age only
            os.utime(lock, (old, old))
            rc, _ = ops.run_toggle([], enable=True)
            self.assertEqual(rc, 0)
            self.assertFalse(lock.exists())

    def test_lock_is_reentrant_and_released_on_error(self) -> None:
        with tempfile.TemporaryDirectory() as td, self._env(Path(td)):
            with ops.ops_lock():
                with ops.ops_lock():
                    self.assertTrue((paths.suite_home() / "ops.lock").exists())
            self.assertFalse((paths.suite_home() / "ops.lock").exists())
            with self.assertRaises(ValueError):
                with ops.ops_lock():
                    raise ValueError("x")
            self.assertFalse((paths.suite_home() / "ops.lock").exists())

    def test_garbage_lock_content_is_stale(self) -> None:
        with tempfile.TemporaryDirectory() as td, self._env(Path(td)):
            lock = paths.suite_home() / "ops.lock"
            lock.parent.mkdir(parents=True)
            lock.write_text("not-a-pid", encoding="utf-8")
            with ops.ops_lock():
                pass


class TestLockEdges(unittest.TestCase):
    def test_old_lock_is_stale_even_with_live_pid(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lock = Path(td) / "ops.lock"
            lock.write_text(str(os.getpid()), encoding="utf-8")
            old = lock.stat().st_mtime - ops._LOCK_STALE_SECONDS - 5
            os.utime(lock, (old, old))
            self.assertTrue(ops._lock_is_stale(lock))
            self.assertTrue(ops._lock_is_stale(Path(td) / "missing.lock"))

    def test_windows_never_signals_pid(self) -> None:
        with mock.patch("prompt_suite.ops.sys.platform", "win32"), mock.patch("os.kill") as kill:
            self.assertTrue(ops._pid_alive(123))
            kill.assert_not_called()

    @unittest.skipIf(os.name == "nt", "POSIX pid probing")
    def test_missing_process_means_dead(self) -> None:
        with mock.patch("os.kill", side_effect=ProcessLookupError):
            self.assertFalse(ops._pid_alive(123))

    @unittest.skipIf(os.name == "nt", "POSIX pid probing")
    def test_permission_error_means_alive(self) -> None:
        with mock.patch("os.kill", side_effect=PermissionError):
            self.assertTrue(ops._pid_alive(123))

    def test_lost_reclaim_race_reports_busy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"PROMPT_SUITE_HOME": td}):
                with (
                    mock.patch("prompt_suite.ops.os.open", side_effect=FileExistsError),
                    mock.patch("prompt_suite.ops._lock_is_stale", return_value=True),
                ):
                    with self.assertRaises(ops.OpsBusyError):
                        with ops.ops_lock():
                            pass


class TestContainment(unittest.TestCase):
    def test_unsafe_reason_branches(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "suite"
            (home / "cache").mkdir(parents=True)
            with mock.patch.dict(os.environ, {"PROMPT_SUITE_HOME": str(home)}):
                self.assertIsNone(ops._unsafe_reason(home / "cache"))
                self.assertIn("outside", ops._unsafe_reason(root / "elsewhere") or "")
                self.assertIn("outside", ops._unsafe_reason(home) or "")
                with mock.patch.object(Path, "resolve", side_effect=OSError("bad")):
                    self.assertIn("cannot resolve", ops._unsafe_reason(home / "cache") or "")

    def test_purge_unlinks_symlinked_cache_without_following(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            victim = root / "victim"
            victim.mkdir()
            (victim / "keep.txt").write_text("keep", encoding="utf-8")
            home = root / "suite"
            home.mkdir()
            (home / "cache").symlink_to(victim, target_is_directory=True)
            with mock.patch.dict(os.environ, {"PROMPT_SUITE_HOME": str(home)}):
                rc, data = ops.run_uninstall([], purge=True, yes=True)
            self.assertEqual(rc, 0)
            self.assertTrue(data["suite_purged"])
            self.assertTrue((victim / "keep.txt").exists())

    def test_purge_removes_empty_suite_home_despite_lock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "suite"
            with mock.patch.dict(os.environ, {"PROMPT_SUITE_HOME": str(home)}):
                rc, data = ops.run_uninstall([], purge=True, yes=True)
            self.assertEqual(rc, 0)
            self.assertTrue(data["suite_purged"])
            self.assertFalse(home.exists())

    def test_uninstall_router_refuses_symlinked_stage_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            victim = root / "victim"
            victim.mkdir()
            (victim / "keep.txt").write_text("keep", encoding="utf-8")
            home = root / "suite"
            home.mkdir()
            (home / "router").symlink_to(victim, target_is_directory=True)
            with mock.patch.dict(os.environ, {"PROMPT_SUITE_HOME": str(home)}):
                rc, data = ops.run_uninstall(["router"])
            self.assertEqual(rc, 1)
            self.assertTrue((victim / "keep.txt").exists())
            self.assertIn("refusing", data["tools"]["router"]["error"])

    def test_purge_refuses_dangerous_suite_home(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "h"
            home.mkdir()
            (home / "cache").mkdir()
            with (
                mock.patch.dict(os.environ, {"PROMPT_SUITE_HOME": str(home)}),
                mock.patch("prompt_suite.ops.Path.home", return_value=home),
            ):
                rc, data = ops.run_uninstall([], purge=True, yes=True)
            self.assertEqual(rc, 1)
            self.assertTrue((home / "cache").exists())
            self.assertFalse(data["suite_purged"])


if __name__ == "__main__":
    unittest.main()
