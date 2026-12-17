"""Tests for promptsuite_shield.config and promptsuite_shield.store."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from promptsuite_shield import config, store


class ConfigStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "shield-home"
        self.env_patch = mock.patch.dict(
            os.environ,
            {"PROMPTSUITE_SHIELD_HOME": str(self.home)},
            clear=False,
        )
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        os.environ.pop("PROMPTSUITE_SHIELD", None)

    def test_data_dir_variants(self) -> None:
        self.assertEqual(config.data_dir(), self.home)
        with mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD_HOME": "", "XDG_DATA_HOME": "/tmp/xdg-test"}):
            with mock.patch.object(sys, "platform", "linux"):
                self.assertEqual(config.data_dir(), Path("/tmp/xdg-test/promptsuite-shield"))
        with mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD_HOME": "", "LOCALAPPDATA": "/tmp/win-app"}):
            with mock.patch.object(sys, "platform", "win32"):
                self.assertEqual(config.data_dir(), Path("/tmp/win-app/promptsuite-shield"))

    def test_config_roundtrip_and_sanitization(self) -> None:
        # Missing / invalid config falls back safely
        self.assertEqual(config.load_config()["preset"], "balanced")
        config.ensure_data_dir()
        config.config_path().write_text("{bad json", encoding="utf-8")
        self.assertEqual(config.load_config()["enabled"], False)
        config.config_path().write_text("[1, 2]", encoding="utf-8")
        self.assertEqual(config.load_config()["enabled"], False)

        raw = {
            "enabled": True,
            "preset": "strict",
            "surfaces": {"prompts": True, "tools": False, "bogus": True},
            "tool_action": "deny",
            "fail_closed": True,
            "copy_redacted": True,
            "retry_window_sec": 45,
            "categories": {"pii_extended": True, "nope": True},
            "disabled_rules": ["  AWS_ACCESS_KEY ", "", 123, "aws_access_key"],
            "rule_actions": {"cmd_rm_rf_root": "deny", "bad": "allow"},
            "custom_rules": [
                {"id": "corp_key", "category": "secret", "severity": "high", "pattern": "CORP_[0-9]+"},
                {"id": "corp_key", "category": "secret", "severity": "high", "pattern": "DUP"},
                {"id": "bad_cat", "category": "nope", "severity": "high", "pattern": "X"},
                {"id": "empty_pat", "category": "secret", "severity": "high", "pattern": ""},
                "not-a-dict",
            ],
            "allowlist": {
                "fingerprints": ["ABCD1234"],
                "rules": ["US_SSN"],
                "paths": ["tests/fixtures/**"],
                "patterns": ["example"],
            },
            "repos": {
                "demo": {
                    "enabled": False,
                    "preset": "safe",
                    "tool_action": "ask",
                    "surfaces": {"tools": False},
                    "disabled_rules": ["credit_card"],
                    "rule_actions": {"cmd_git_force_push": "deny"},
                    "allowlist": {"paths": ["fixtures/*"]},
                },
                "": {"enabled": True},
                "empty_repo": {},
            },
        }
        p = config.save_config(raw)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(self.home.stat().st_mode), 0o700)

        loaded = config.load_config()
        self.assertTrue(loaded["enabled"])
        self.assertEqual(loaded["preset"], "strict")
        self.assertEqual(loaded["surfaces"], {"prompts": True, "tools": False})
        self.assertEqual(loaded["disabled_rules"], ["aws_access_key"])
        self.assertEqual(loaded["rule_actions"], {"cmd_rm_rf_root": "deny"})
        self.assertEqual(len(loaded["custom_rules"]), 1)
        self.assertEqual(loaded["allowlist"]["fingerprints"], ["abcd1234"])
        self.assertIn("demo", loaded["repos"])
        self.assertNotIn("empty_repo", loaded["repos"])

        # Invalid inner fields degrade cleanly
        bad_inner = config._merge_defaults(
            {
                "surfaces": "bad",
                "categories": "bad",
                "disabled_rules": "bad",
                "rule_actions": "bad",
                "custom_rules": "bad",
                "allowlist": "bad",
                "repos": "bad",
            }
        )
        self.assertEqual(bad_inner["surfaces"], {"prompts": True, "tools": True})

    def test_effective_config_and_env_overrides(self) -> None:
        cfg = config.default_config()
        cfg["enabled"] = True
        cfg["disabled_rules"] = ["rule_a"]
        cfg["allowlist"]["paths"] = ["a/*"]
        cfg["repos"]["demo"] = {
            "enabled": False,
            "preset": "safe",
            "tool_action": "deny",
            "surfaces": {"tools": False},
            "disabled_rules": ["rule_a", "rule_b"],
            "rule_actions": {"cmd_rm_rf_root": "deny"},
            "allowlist": {"paths": ["a/*", "b/*"]},
        }
        eff = config.effective_config(cfg, repo="demo")
        self.assertFalse(eff["enabled"])
        self.assertEqual(eff["preset"], "safe")
        self.assertEqual(eff["tool_action"], "deny")
        self.assertFalse(eff["surfaces"]["tools"])
        self.assertEqual(eff["disabled_rules"], ["rule_a", "rule_b"])
        self.assertEqual(eff["allowlist"]["paths"], ["a/*", "b/*"])

        with mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD": "0"}):
            self.assertTrue(config.env_bypass())
            self.assertFalse(config.effective_config(cfg)["enabled"])
        with mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD": "1"}):
            self.assertFalse(config.env_bypass())
            self.assertTrue(config.effective_config(cfg, repo="demo")["enabled"])

    def test_detect_repo_and_atomic_write_error(self) -> None:
        repo = Path(self.tmp.name) / "my-proj"
        sub = repo / "src" / "pkg"
        sub.mkdir(parents=True)
        (repo / ".git").mkdir()
        self.assertEqual(config.detect_repo(str(sub)), "my-proj")

        plain = Path(self.tmp.name) / "plain-dir"
        plain.mkdir()
        self.assertEqual(config.detect_repo(str(plain)), "plain-dir")

        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                config.atomic_write_text(self.home / "fail.txt", "abc")

    def test_store_events_salt_fingerprint_retry_prune_errors(self) -> None:
        # Salt created and reused
        s1 = store.hash_salt()
        self.assertEqual(len(s1), 32)
        self.assertEqual(store.hash_salt(), s1)

        fp1 = store.fingerprint("aws_access_key", "AKIAIOSFODNN7EXAMPLE")
        fp2 = store.fingerprint("aws_access_key", "AKIAIOSFODNN7EXAMPLE")
        self.assertEqual(len(fp1), 16)
        self.assertEqual(fp1, fp2)

        # Fallback when salt cannot be persisted
        with mock.patch.object(store, "hash_salt", return_value=b""):
            self.assertEqual(len(store.fingerprint("r", "v")), 16)

        # Corrupt or empty salt regenerated
        config.salt_path().write_text("not-hex!", encoding="utf-8")
        self.assertEqual(len(store.hash_salt()), 32)
        config.salt_path().write_text("", encoding="utf-8")
        self.assertEqual(len(store.hash_salt()), 32)

        # Concurrent salt creation converges on identical 32-byte 0o600 salt
        import os
        import stat
        from concurrent.futures import ThreadPoolExecutor

        config.salt_path().unlink()
        with ThreadPoolExecutor(max_workers=4) as pool:
            salts = list(pool.map(lambda _: store.hash_salt(), range(8)))
        self.assertEqual(len(set(salts)), 1)
        self.assertEqual(len(salts[0]), 32)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(config.salt_path().stat().st_mode), 0o600)

        # FileExistsError fallback on os.link reads peer-created salt without temp leftovers
        config.salt_path().unlink()

        def race_link(src, dst):
            with open(dst, "w", encoding="utf-8") as f:
                f.write(("ab" * 32) + "\n")
            raise FileExistsError("peer won")

        with mock.patch("promptsuite_shield.store.os.link", side_effect=race_link):
            self.assertEqual(store.hash_salt(), b"\xab" * 32)
        self.assertEqual(list(config.salt_path().parent.glob(".salt-*")), [])

        # Unwritable salt returns empty bytes
        config.salt_path().unlink()
        with mock.patch.object(config, "ensure_data_dir", side_effect=OSError("ro")):
            self.assertEqual(store.hash_salt(), b"")

        # Empty events
        self.assertEqual(store.read_events(), [])
        self.assertEqual(store.tail_events(), [])
        self.assertEqual(store.prune_events(days=30), 0)

        old_ts = (datetime.now(timezone.utc) - timedelta(days=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
        now_ts = store.utc_now_iso()
        store.append_event(
            client="claude",
            surface="prompt",
            action="block",
            rule_id="aws_access_key",
            category="secret",
            severity="high",
            repo="demo",
            fp=fp1,
            ts=old_ts,
        )
        store.append_event(
            client="copilot",
            surface="tool",
            action="ask",
            rule_id="cmd_rm_rf_root",
            category="command",
            severity="high",
            repo="demo",
            fp="1122334455667788",
            ts=now_ts,
        )
        # Inject corrupt / non-dict / blank lines to verify resilient reader
        with config.events_path().open("a", encoding="utf-8") as f:
            f.write("\n{bad\n[1,2]\n")

        self.assertEqual(len(store.read_events()), 2)
        self.assertEqual(len(store.read_events(days=7)), 1)
        self.assertEqual(store.tail_events(limit=1)[0]["rule_id"], "cmd_rm_rf_root")
        self.assertEqual(store.tail_events(limit=0), [])

        for by in store.EVENT_GROUP_FIELDS:
            summary = store.summarize_events(days=7, group_by=by)
            self.assertEqual(summary["total"], 1)
        with self.assertRaises(ValueError):
            store.summarize_events(days=7, group_by="invalid")

        before = config.events_path().read_bytes()
        self.assertEqual(store.prune_events(days=30, dry_run=True), 1)
        self.assertEqual(config.events_path().read_bytes(), before)
        self.assertEqual(store.prune_events(days=30), 1)
        self.assertEqual(len(store.read_events()), 1)

        # Redacted prompt save + soft retry flow
        rp = store.save_redacted_prompt("hello [REDACTED:US_SSN:1]")
        self.assertEqual(rp.read_text(encoding="utf-8"), "hello [REDACTED:US_SSN:1]")
        self.assertFalse(store.check_and_clear_retry("p1"))
        store.record_soft_retry("p1", window_sec=30)
        self.assertFalse(store.check_and_clear_retry("p2"))
        self.assertTrue(store.check_and_clear_retry("p1"))
        self.assertFalse(store.check_and_clear_retry("p1"))  # consumed

        # Expired / corrupt retry state
        config.retry_state_path().write_text(
            json.dumps({"hash": store.prompt_hash("p3"), "expires_at": time.time() - 5}),
            encoding="utf-8",
        )
        self.assertFalse(store.check_and_clear_retry("p3"))
        config.retry_state_path().write_text("[1]", encoding="utf-8")
        self.assertFalse(store.check_and_clear_retry("p3"))
        config.retry_state_path().write_text(json.dumps({"hash": 123, "expires_at": "bad"}), encoding="utf-8")
        self.assertFalse(store.check_and_clear_retry("p3"))

        # Errors log
        self.assertEqual(store.read_recent_errors(), [])
        store.log_error("test", RuntimeError("boom"))
        self.assertEqual(len(store.read_recent_errors(3)), 1)
        self.assertEqual(store.read_recent_errors(0), [])
        with mock.patch.object(store, "_append_line", side_effect=OSError("fail")):
            store.log_error("test", RuntimeError("ignored"))

        # ISO edge
        self.assertIsNone(store._parse_iso(""))
        self.assertIsNone(store._parse_iso("not-a-date"))


if __name__ == "__main__":
    unittest.main()
