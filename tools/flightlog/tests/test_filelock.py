"""Tests for the vendored filelock helper."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from promptsuite_flightlog import filelock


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
