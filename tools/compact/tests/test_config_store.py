"""Tests for tokens, config, SQLite stats store, failure ring buffer, and guard state."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_compact import config, store, tokens


class TestTokens(unittest.TestCase):
    def test_estimate_and_measure(self) -> None:
        self.assertEqual(tokens.estimate_tokens(""), 0)
        self.assertEqual(tokens.estimate_tokens("a"), 1)
        self.assertEqual(tokens.estimate_tokens("abcd" * 5), 5)
        self.assertEqual(tokens.count_lines(""), 0)
        self.assertEqual(tokens.count_lines("a\nb\n"), 2)
        res = tokens.measure("x" * 400, "x" * 100, omitted_lines=5)
        self.assertEqual(res.chars_saved, 300)
        self.assertEqual(res.tokens_saved, 75)
        self.assertEqual(res.pct_saved, 75.0)
        empty = tokens.measure("", "")
        self.assertEqual(empty.pct_saved, 0.0)

    def test_format_tokens(self) -> None:
        self.assertEqual(tokens.format_tokens(500), "500")
        self.assertEqual(tokens.format_tokens(1500), "1.5K")
        self.assertEqual(tokens.format_tokens(2_500_000), "2.5M")


class TestConfigAndStore(unittest.TestCase):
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

    def test_data_dir_variants(self) -> None:
        with mock.patch.dict(os.environ, {"PROMPTSUITE_COMPACT_HOME": ""}, clear=False):
            with mock.patch.object(sys, "platform", "linux"):
                with mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.tmp.name}, clear=False):
                    self.assertEqual(config.data_dir(), Path(self.tmp.name) / "promptsuite-compact")
            with mock.patch.object(sys, "platform", "win32"):
                with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp.name}, clear=False):
                    self.assertEqual(config.data_dir(), Path(self.tmp.name) / "promptsuite-compact")

    def test_config_roundtrip_and_invalid_values(self) -> None:
        self.assertFalse(config.load_config()["enabled"])
        cfg = config.default_config()
        cfg["enabled"] = True
        cfg["preset"] = "aggressive"
        cfg["max_lines"] = 80
        cfg["disabled_commands"] = ["Git Diff", ""]
        cfg["guard"] = {"enabled": True, "max_tokens": 1500, "copy": True, "preset": "safe"}
        cfg["repos"] = {
            "my-repo": {
                "enabled": False,
                "preset": "safe",
                "max_lines": 50,
                "disabled_commands": ["pytest"],
            },
            "empty": {},
            "bad": "not-a-dict",
        }
        path = config.save_config(cfg)
        self.assertTrue(path.exists())
        loaded = config.load_config()
        self.assertTrue(loaded["enabled"])
        self.assertEqual(loaded["preset"], "aggressive")
        self.assertEqual(loaded["disabled_commands"], ["git diff"])
        self.assertIn("my-repo", loaded["repos"])
        self.assertNotIn("empty", loaded["repos"])

        # Effective config merges per-repo overrides and env vars
        eff = config.effective_config(loaded, repo="my-repo")
        self.assertFalse(eff["enabled"])
        self.assertEqual(eff["preset"], "safe")
        self.assertEqual(eff["max_lines"], 50)
        self.assertEqual(eff["disabled_commands"], ["git diff", "pytest"])

        with mock.patch.dict(os.environ, {"PROMPTSUITE_COMPACT": "1"}):
            self.assertTrue(config.effective_config(loaded, repo="my-repo")["enabled"])
        with mock.patch.dict(os.environ, {"PROMPTSUITE_COMPACT": "0"}):
            self.assertFalse(config.effective_config(loaded)["enabled"])
            self.assertTrue(config.env_bypass())
            self.assertTrue(config.env_guard_bypass())
        with mock.patch.dict(os.environ, {"PROMPTSUITE_COMPACT": "", "PROMPTSUITE_COMPACT_GUARD": "off"}):
            self.assertTrue(config.env_guard_bypass())

        # Corrupted or non-dict JSON falls back safely
        config.config_path().write_text("{not-json", encoding="utf-8")
        self.assertFalse(config.load_config()["enabled"])
        config.config_path().write_text("[]", encoding="utf-8")
        self.assertFalse(config.load_config()["enabled"])

    def test_detect_repo(self) -> None:
        repo_root = Path(self.tmp.name) / "demo-repo"
        sub = repo_root / "a" / "b"
        sub.mkdir(parents=True)
        (repo_root / ".git").mkdir()
        self.assertEqual(config.detect_repo(str(sub)), "demo-repo")
        plain = Path(self.tmp.name) / "plain-dir"
        plain.mkdir()
        self.assertEqual(config.detect_repo(str(plain)), "plain-dir")

    def test_store_stats_and_tail(self) -> None:
        self.assertIsNone(store.schema_version())
        self.assertEqual(store.fetch_tail(), [])
        self.assertEqual(store.fetch_stats()["runs"], 0)
        store.init_db()
        self.assertEqual(store.schema_version(), store.SCHEMA_VERSION)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(config.data_dir().stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(config.db_path().stat().st_mode), 0o600)

        now = time.time()
        store.record_event(
            surface="tool",
            command="pytest",
            preset="balanced",
            chars_in=400,
            chars_out=100,
            lines_in=20,
            lines_out=5,
            tokens_in=100,
            tokens_out=25,
            exit_code=0,
            repo="alpha",
            ts=now - 10,
        )
        store.record_event(
            surface="text",
            command="text:safe",
            preset="safe",
            chars_in=800,
            chars_out=200,
            lines_in=40,
            lines_out=10,
            tokens_in=200,
            tokens_out=50,
            repo="beta",
            ts=now - 86400 * 10,
        )
        tail = store.fetch_tail(limit=5)
        self.assertEqual(len(tail), 2)
        self.assertEqual(tail[0]["command"], "pytest")

        all_stats = store.fetch_stats(group_by="surface")
        self.assertEqual(all_stats["runs"], 2)
        self.assertEqual(all_stats["tokens_saved"], 225)
        self.assertEqual(len(all_stats["groups"]), 2)

        recent = store.fetch_stats(days=2, group_by="repo")
        self.assertEqual(recent["runs"], 1)
        self.assertEqual(recent["groups"][0]["key"], "alpha")

    def test_failure_raw_ring_buffer_and_redaction(self) -> None:
        self.assertEqual(store.list_raw_failures(), [])
        self.assertIsNone(store.read_raw_failure())
        ids = []
        for i in range(store.RAW_RING_LIMIT + 3):
            rid = store.save_failure_raw(f"pytest #{i}", 1, f"failure body {i}\n")
            ids.append(rid)
            time.sleep(0.002)
        listed = store.list_raw_failures()
        self.assertEqual(len(listed), store.RAW_RING_LIMIT)
        latest = store.read_raw_failure()
        assert latest is not None
        self.assertIn(f"failure body {store.RAW_RING_LIMIT + 2}", latest[1])
        specific = store.read_raw_failure(ids[-2])
        assert specific is not None
        self.assertEqual(specific[0], ids[-2])
        # Path traversal and unknown IDs return None
        self.assertIsNone(store.read_raw_failure("../etc/passwd"))
        self.assertIsNone(store.read_raw_failure("does-not-exist"))
        if sys.platform != "win32":
            p = Path(listed[0]["path"])
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)

        # Secrets and PII in both command and stdout/stderr are redacted cleanly
        aws_key = "AKIA" + "IOSFODNN7EXAMPLE"
        sec_id = store.save_failure_raw(
            "curl -H 'Authorization: Bearer my_secret_token_98765'",
            1,
            f"aws={aws_key}\napi_key=\"prod_secret_98765\"\nssn=123-45-6789\ncc=4532-0151-1283-0366 bad=4532-0151-1283-0367\nalready=\"[REDACTED]\"\n",
        )
        sec_entry = store.read_raw_failure(sec_id)
        assert sec_entry is not None
        body = sec_entry[1]
        self.assertNotIn(aws_key, body)
        self.assertNotIn("my_secret_token_98765", body)
        self.assertNotIn("prod_secret_98765", body)
        self.assertNotIn("123-45-6789", body)
        self.assertNotIn("4532-0151-1283-0366", body)
        self.assertIn("4532-0151-1283-0367", body)
        self.assertIn("api_key=\"[REDACTED]\"", body)

    def test_guard_retry_bypass(self) -> None:
        self.assertFalse(store.check_and_clear_guard_retry("hello"))
        out = store.save_guard_block("original prompt", "short prompt", now=1000.0)
        self.assertEqual(out.read_text(encoding="utf-8"), "short prompt")
        # Expired window does not bypass
        self.assertFalse(store.check_and_clear_guard_retry("original prompt", now=2000.0))
        # Different prompt does not bypass
        self.assertFalse(store.check_and_clear_guard_retry("other prompt", now=1050.0))
        # Exact retry within window bypasses and clears state
        self.assertTrue(store.check_and_clear_guard_retry("original prompt", now=1050.0))
        self.assertFalse(store.check_and_clear_guard_retry("original prompt", now=1055.0))

        # Corrupt guard state fails closed (returns False)
        config.guard_state_path().write_text("bad json", encoding="utf-8")
        self.assertFalse(store.check_and_clear_guard_retry("original prompt"))

        # Empty raw directory returns None on read_raw_failure()
        config.raw_dir().mkdir(parents=True, exist_ok=True)
        self.assertIsNone(store.read_raw_failure())

        # atomic_write_text cleans up temp file on replace failure
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                config.atomic_write_text(Path(self.tmp.name) / "fail.txt", "data")


if __name__ == "__main__":
    unittest.main()


class TestSchemaVersionRobust(unittest.TestCase):
    def test_unreadable_database_reports_unknown_not_a_crash(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "promptsuite-compact.db"
            bad.write_bytes(b"this is not a sqlite database" * 50)
            with mock.patch.object(config, "db_path", return_value=bad):
                self.assertIsNone(store.schema_version())
