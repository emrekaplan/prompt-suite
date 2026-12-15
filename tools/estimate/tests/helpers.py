"""Shared test fixtures: an isolated HOME, data dir, and fake repo."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class IsolatedCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.data = self.root / "data"
        self.repo = self.root / "work" / "myrepo"
        (self.repo / ".git").mkdir(parents=True)
        env = {
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "PROMPTSUITE_ESTIMATE_HOME": str(self.data),
            "CLAUDE_CONFIG_DIR": str(self.home / ".claude"),
            "COPILOT_HOME": str(self.home / ".copilot"),
        }
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in ("PROMPTSUITE_ESTIMATE", "COPILOT_OTEL_FILE_EXPORTER_PATH"):
            os.environ.pop(key, None)

    def write(self, rel: str, text: str, base: Path | None = None) -> Path:
        path = (base or self.repo) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path
