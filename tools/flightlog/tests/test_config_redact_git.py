"""Tests for config, redact, and gitinfo modules."""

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

from promptsuite_flightlog import config, gitinfo, redact


class ConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "fl-home"
        patcher = mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG_HOME": str(self.home)}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_data_dir_platforms_and_permissions(self) -> None:
        with mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG_HOME": ""}, clear=False):
            with mock.patch.object(config.sys, "platform", "linux"), mock.patch.dict(
                os.environ, {"XDG_DATA_HOME": str(self.root / "xdg")}
            ):
                self.assertEqual(config.data_dir(), self.root / "xdg" / "promptsuite-flightlog")
            with mock.patch.object(config.sys, "platform", "win32"), mock.patch.dict(
                os.environ, {"LOCALAPPDATA": str(self.root / "local")}
            ):
                self.assertEqual(config.data_dir(), self.root / "local" / "promptsuite-flightlog")
        config.ensure_dirs()
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(self.home.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(config.segments_dir().stat().st_mode), 0o700)

    def test_config_load_save_corrupt_and_salt(self) -> None:
        cfg = config.load_config()
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["preset"], "standard")
        cfg["enabled"] = True
        cfg["preset"] = "forensic"
        cfg["anchor"] = {"file": str(self.root / "a.jsonl")}
        cfg["signing"] = {"ssh_key": str(self.root / "k"), "namespace": "ns"}
        config.save_config(cfg)
        loaded = config.load_config()
        self.assertTrue(loaded["enabled"])
        self.assertEqual(loaded["preset"], "forensic")
        self.assertEqual(config.preset_limits(loaded)["max_payload_bytes"], 131072)

        config.config_path().write_text("{corrupt", encoding="utf-8")
        self.assertEqual(config.load_config()["preset"], "standard")
        config.config_path().write_text("[]", encoding="utf-8")
        self.assertEqual(config.load_config()["preset"], "standard")
        config.config_path().write_text(json.dumps({"max_segment_bytes": 10, "preset": "nope"}), encoding="utf-8")
        self.assertEqual(config.load_config()["max_segment_bytes"], config.DEFAULT_CONFIG["max_segment_bytes"])

        salt1 = config.get_salt()
        salt2 = config.get_salt()
        self.assertEqual(len(salt1), 32)
        self.assertEqual(salt1, salt2)

        # Salt race / fallback paths
        config.salt_path().unlink()
        with mock.patch("os.link", side_effect=OSError("no link")):
            salt3 = config.get_salt()
            self.assertEqual(len(salt3), 32)
        config.salt_path().unlink()

        def _race_link(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
            Path(dst).write_text("aa" * 32 + "\n", encoding="utf-8")
            raise FileExistsError

        with mock.patch("os.link", side_effect=_race_link):
            salt4 = config.get_salt()
            self.assertEqual(salt4, bytes.fromhex("aa" * 32))

    def test_atomic_write_cleanup_user_host_errors_and_unsafe_purge(self) -> None:
        target = self.home / "test.txt"
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                config.atomic_write_text(target, "hello")
        with mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG_USER": "pilot-1"}):
            self.assertEqual(config.username(), "pilot-1")
        with mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG_USER": ""}):
            with mock.patch("getpass.getuser", side_effect=RuntimeError("no user")):
                self.assertEqual(config.username(), "unknown")
        with mock.patch("socket.gethostname", side_effect=OSError("x")):
            self.assertEqual(config.hostname(), "unknown")

        config.log_error("ctx", ValueError("bad"))
        config.log_error("ctx2", "plain message")
        self.assertEqual(len(config.read_recent_errors(2)), 2)
        with mock.patch("promptsuite_flightlog.config.ensure_dirs", side_effect=OSError("ro")):
            config.log_error("ctx3", "ignored")

        sym = self.root / "sym"
        sym.symlink_to(self.home)
        self.assertIsNotNone(config.unsafe_purge_reason(sym))
        self.assertIsNotNone(config.unsafe_purge_reason(Path("/")))
        self.assertIsNotNone(config.unsafe_purge_reason(Path.home()))
        self.assertIsNotNone(config.unsafe_purge_reason(Path(tempfile.gettempdir())))
        self.assertIsNone(config.unsafe_purge_reason(self.home))


class RedactTests(unittest.TestCase):
    def test_scrub_hmac_and_prepare_presets(self) -> None:
        aws = "AKIA" + "IOSFODNN7EXAMPLE"
        cc_ok = "4532-0151-1283-0366"
        cc_bad = "4532-0151-1283-0367"
        raw = f"aws={aws} cc={cc_ok} bad={cc_bad} api_key=\"secret_value_123456\" already=[REDACTED]"
        cleaned, count = redact.scrub_text(raw)
        self.assertEqual(count, 3)
        self.assertNotIn(aws, cleaned)
        self.assertNotIn(cc_ok, cleaned)
        self.assertIn(cc_bad, cleaned)
        # Re-scrubbing already redacted string leaves count=0
        _, count2 = redact.scrub_text(cleaned)
        self.assertEqual(count2, 0)

        salt = b"0" * 32
        self.assertEqual(len(redact.hmac_text("abc", salt)), 64)
        self.assertEqual(len(redact.hmac_text("abc", b"")), 64)

        payload = {
            "tool_name": "Bash",
            "command": f"echo {aws}",
            "items": ["safe", f"token={aws}"],
            "nested": {"prompt": "x" * 600},
        }
        minimal, m_red, m_trunc = redact.prepare_payload(payload, max_bytes=0, salt=salt)
        self.assertTrue(minimal["omitted_by_preset"])
        self.assertNotIn("command", minimal)
        self.assertEqual(minimal["tool_name"], "Bash")
        self.assertEqual((m_red, m_trunc), (0, False))

        std, s_red, s_trunc = redact.prepare_payload(payload, max_bytes=220, salt=salt)
        self.assertEqual(s_red, 2)
        self.assertTrue(s_trunc)
        self.assertNotIn(aws, json.dumps(std))

        tiny, _, t_trunc = redact.prepare_payload({"tool_name": "Read", "text": "x" * 500}, max_bytes=90, salt=salt)
        self.assertTrue(t_trunc)
        self.assertIn("raw_hmac", tiny)

    def test_sha256_file_edges(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.txt"
            p.write_bytes(b"hello")
            digest, size = redact.sha256_file(p)
            self.assertEqual(size, 5)
            self.assertEqual(digest, redact.sha256_bytes(b"hello"))
            self.assertEqual(redact.sha256_file(p, max_bytes=2), (None, 5))
            self.assertEqual(redact.sha256_file(Path(td) / "missing"), (None, None))
            with mock.patch("pathlib.Path.open", side_effect=OSError("perm")):
                self.assertEqual(redact.sha256_file(p), (None, None))


class GitInfoTests(unittest.TestCase):
    def test_git_meta_worktree_packed_refs_and_checkpoints(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            self.assertIsNone(gitinfo.read_git_meta(None)["repo"])
            plain = root / "plain"
            plain.mkdir()
            (plain / "f.txt").write_text("hi", encoding="utf-8")
            self.assertIsNone(gitinfo.read_git_meta(str(plain / "f.txt"))["head"])
            self.assertIsNone(gitinfo.git_checkpoint(str(plain))["dirty"])

            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@e.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            (repo / "app.py").write_text("print(1)\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
            meta = gitinfo.read_git_meta(str(repo))
            self.assertEqual(meta["repo"], "repo")
            self.assertIsNotNone(meta["head"])

            # Packed refs fallback + detached HEAD + worktree pointer
            git_dir = repo / ".git"
            ref_name = (git_dir / "HEAD").read_text(encoding="utf-8").strip().removeprefix("ref:").strip()
            ref_path = git_dir / ref_name
            sha = ref_path.read_text(encoding="utf-8").strip()
            ref_path.unlink()
            (git_dir / "packed-refs").write_text(f"# pack-refs with: peeled fully-peeled sorted\n{sha} {ref_name}\n", encoding="utf-8")
            self.assertEqual(gitinfo.read_git_meta(str(repo))["head"], sha)

            wt = root / "wt"
            wt.mkdir()
            wt_git = root / "wt-git"
            wt_git.mkdir()
            (wt_git / "HEAD").write_text(sha + "\n", encoding="utf-8")
            (wt / ".git").write_text(f"gitdir: {wt_git}\n", encoding="utf-8")
            self.assertEqual(gitinfo.read_git_meta(str(wt))["head"], sha)
            (wt / ".git").write_text("not-gitdir", encoding="utf-8")
            self.assertIsNone(gitinfo.read_git_meta(str(wt))["head"])

            # Restore normal ref & modify file with secret for forensic diff scrubbing
            ref_path.parent.mkdir(parents=True, exist_ok=True)
            ref_path.write_text(sha + "\n", encoding="utf-8")
            aws = "AKIA" + "IOSFODNN7EXAMPLE"
            (repo / "app.py").write_text(f"k = '{aws}'\n" + "x" * 200, encoding="utf-8")
            snap = gitinfo.git_checkpoint(str(repo), include_diff=True, max_diff_bytes=120)
            self.assertTrue(snap["dirty"])
            self.assertNotIn(aws, snap["diff"])
            self.assertTrue(snap["diff_truncated"])
            self.assertGreaterEqual(snap["diff_redactions"], 1)

            # hash_workspace_file relative path resolution
            fh = gitinfo.hash_workspace_file("app.py", str(repo))
            self.assertTrue(fh["exists"])
            self.assertIsNotNone(fh["sha256"])

            # Missing git binary graceful fallback
            snap_err = gitinfo.git_checkpoint(str(repo), runner=mock.Mock(side_effect=OSError("no git")))
            self.assertIsNone(snap_err["dirty"])
