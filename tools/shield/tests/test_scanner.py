"""Tests for promptsuite_shield.scan (files, dirs, git --staged, text/JSON/SARIF)."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_shield import config, scan


class ScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "shield-home"
        self.env_patch = mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD_HOME": str(self.home)}, clear=False)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        self.cfg = config.default_config()

    def test_scan_paths_skips_binaries_and_ignored_dirs_and_large_files(self) -> None:
        root = Path(self.tmp.name) / "project"
        (root / ".git").mkdir(parents=True)
        (root / "src").mkdir(parents=True)
        (root / ".git" / "config").write_text("AKIAIOSFODNN7EXAMPLE\n", encoding="utf-8")
        (root / "src" / "app.py").write_text('k = "AKIAIOSFODNN7EXAMPLE"\nssn = "123-45-6789"\n', encoding="utf-8")
        (root / "src" / "bin.dat").write_bytes(b"\x00\x01AKIAIOSFODNN7EXAMPLE")
        (root / "src" / "clean.txt").write_text("hello world\n", encoding="utf-8")

        findings, count = scan.scan_paths([str(root), str(root / "src" / "clean.txt")], self.cfg)
        self.assertEqual(count, 4)
        self.assertEqual({f.rule_id for f in findings}, {"aws_access_key", "us_ssn"})

        # Text, JSON, SARIF outputs
        txt = scan.format_text(findings)
        self.assertIn("aws_access_key", txt)
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", txt)
        self.assertEqual(scan.format_text([]), "No findings.")

        js = json.loads(scan.format_json(findings, files_scanned=count))
        self.assertEqual(js["total"], 2)
        self.assertEqual(js["files_scanned"], count)

        sarif = json.loads(scan.format_sarif(findings))
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertEqual(len(sarif["runs"][0]["results"]), 2)
        levels = {r["ruleId"]: r["level"] for r in sarif["runs"][0]["results"]}
        self.assertEqual(levels, {"aws_access_key": "error", "us_ssn": "warning"})

        # Missing target raises FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            scan.scan_paths([str(root / "missing.txt")], self.cfg)

        # Oversized file and OSError skipped
        big = root / "src" / "big.txt"
        big.write_text("AKIAIOSFODNN7EXAMPLE", encoding="utf-8")
        with mock.patch.object(scan, "_MAX_FILE_BYTES", 5):
            self.assertEqual(scan.scan_file(big, self.cfg), [])
        self.assertEqual(scan.scan_file(root / "no-such-file", self.cfg), [])

    def test_parse_staged_diff_and_scan_staged(self) -> None:
        diff = "\n".join(
            [
                "diff --git a/deleted.txt b/deleted.txt",
                "+++ /dev/null",
                "@@ -1 +0,0 @@",
                "-old",
                "diff --git a/src/a.py b/src/a.py",
                "+++ b/src/a.py",
                "@@ -0,0 +10,2 @@",
                '+k = "AKIAIOSFODNN7EXAMPLE"',
                "+ok = 1",
                "+++ plain.txt",
                "@@ -1 +1 @@",
                "+clean",
            ]
        )
        parsed = scan.parse_staged_diff(diff)
        self.assertEqual(parsed[0][0], "src/a.py")
        self.assertEqual(parsed[0][1], 10)
        self.assertEqual(parsed[2][0], "plain.txt")

        # Real git repo staged scan
        repo = Path(self.tmp.name) / "gitrepo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        (repo / "secret.py").write_text('x = 1\nk = "AKIAIOSFODNN7EXAMPLE"\n', encoding="utf-8")
        subprocess.run(["git", "add", "secret.py"], cwd=repo, check=True)

        findings, files_scanned = scan.scan_staged(self.cfg, cwd=str(repo))
        self.assertEqual(files_scanned, 1)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].path, "secret.py")
        self.assertEqual(findings[0].line, 2)

        # Non-git dir raises RuntimeError
        non_git = Path(self.tmp.name) / "nongit"
        non_git.mkdir()
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess(["git"], 128, "", "not a git repo")):
            with self.assertRaises(RuntimeError):
                scan.scan_staged(self.cfg, cwd=str(non_git))


if __name__ == "__main__":
    unittest.main()
