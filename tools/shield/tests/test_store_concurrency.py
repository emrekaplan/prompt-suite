"""Shield's event log and error log stay correct under concurrent hooks and long use."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from promptsuite_shield import config, filelock, store


def _event(fp: str, ts: str | None = None) -> None:
    store.append_event(
        client="claude", surface="prompt", action="block", rule_id="r", category="c", severity="high",
        repo="repo", fp=fp, ts=ts,
    )


class StoreConcurrencyTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD_HOME": str(Path(tmp.name) / "home")}, clear=False)
        env.start()
        self.addCleanup(env.stop)

    def test_prune_does_not_drop_an_event_appended_while_it_runs(self) -> None:
        old = (datetime.now(timezone.utc) - timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
        _event("old", ts=old)
        _event("recent")
        real_read = store.read_events
        threads: list[threading.Thread] = []

        def read_then_race(**kwargs):  # type: ignore[no-untyped-def]
            events = real_read(**kwargs)
            thread = threading.Thread(target=_event, args=("late",))
            thread.start()
            threads.append(thread)
            time.sleep(0.2)  # let the append race the prune's rewrite
            return events

        with mock.patch.object(store, "read_events", read_then_race):
            self.assertEqual(store.prune_events(days=30), 1)
        threads[0].join(timeout=5)
        self.assertEqual(sorted(e["fingerprint"] for e in real_read()), ["late", "recent"])

    def test_many_parallel_appends_are_all_kept(self) -> None:
        workers = [threading.Thread(target=_event, args=(f"fp{i}",)) for i in range(25)]
        for w in workers:
            w.start()
        for w in workers:
            w.join(timeout=10)
        self.assertEqual(len(store.read_events()), 25)

    def test_error_log_is_bounded_and_read_cheaply(self) -> None:
        config.ensure_data_dir()
        config.errors_log_path().write_text("old line\n" * 20000, encoding="utf-8")  # 180 KB legacy log
        store.log_error("ctx", RuntimeError("fresh"))
        self.assertLessEqual(config.errors_log_path().stat().st_size, 64 * 1024)
        self.assertIn("RuntimeError: fresh", store.read_recent_errors(1)[0])


class FileLockTests(unittest.TestCase):
    def test_second_holder_times_out_then_acquires_after_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "x.lock"
            with filelock.locked(lock):
                with self.assertRaises(TimeoutError):
                    with filelock.locked(lock, timeout=0.05):
                        self.fail("lock should be held")
            with filelock.locked(lock, timeout=0.5):
                pass


if __name__ == "__main__":
    unittest.main()
