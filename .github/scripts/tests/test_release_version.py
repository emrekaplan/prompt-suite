"""Tests for .github/scripts/release_version.py. Run: python -m unittest discover -s .github/scripts/tests"""

from __future__ import annotations

import importlib.util
import shutil
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "release_version.py"
spec = importlib.util.spec_from_file_location("release_version", SCRIPT)
rv = importlib.util.module_from_spec(spec)
sys.modules["release_version"] = rv
assert spec.loader
spec.loader.exec_module(rv)

REPO_ROOT = SCRIPT.parents[2]
VERSIONED = [
    "README.md",
    "modules/router/plugin.json",
    "modules/router/.claude-plugin/plugin.json",
    "modules/telemetry/prompt_telemetry/__init__.py",
]


class ParseCommitTest(unittest.TestCase):
    def test_types(self):
        cases = {
            "feat: add x": ("feat", False),
            "feat(router)!: drop y": ("feat", True),
            "Fix(telemetry): z": ("fix", False),
            "chore: bump": ("chore", False),
            "Update README with badges": (None, False),
            "feat:missing space": (None, False),
            "Merge pull request #1 from a/b": (None, False),
        }
        for msg, (ctype, breaking) in cases.items():
            c = rv.parse_commit("a" * 40, msg)
            self.assertEqual((c.type, c.breaking), (ctype, breaking), msg)

    def test_breaking_footer(self):
        c = rv.parse_commit("a" * 40, "fix: x\n\nBREAKING CHANGE: config renamed")
        self.assertTrue(c.breaking)
        c = rv.parse_commit("a" * 40, "fix: x\n\nBREAKING-CHANGE: config renamed")
        self.assertTrue(c.breaking)
        # A footer on a non-conventional commit does not count.
        c = rv.parse_commit("a" * 40, "Tweak\n\nBREAKING CHANGE: nope")
        self.assertFalse(c.breaking)


class DecideBumpTest(unittest.TestCase):
    def bump(self, *msgs, fallback="patch"):
        return rv.decide_bump([rv.parse_commit(str(i), m) for i, m in enumerate(msgs)], fallback)[0]

    def test_rules(self):
        self.assertEqual(self.bump("fix: a", "feat!: b"), "major")
        self.assertEqual(self.bump("fix: a", "feat: b", "Random"), "minor")
        self.assertEqual(self.bump("fix: a", "docs: b"), "patch")
        self.assertEqual(self.bump("chore: a"), "patch")
        self.assertEqual(self.bump("Update README", "Merge pull request #2 from x/y"), "patch")
        self.assertEqual(self.bump("Update README", fallback="minor"), "minor")

    def test_bump_and_parse(self):
        self.assertEqual(rv.bump((1, 2, 3), "major"), (2, 0, 0))
        self.assertEqual(rv.bump((1, 2, 3), "minor"), (1, 3, 0))
        self.assertEqual(rv.bump((1, 2, 3), "patch"), (1, 2, 4))
        with self.assertRaises(ValueError):
            rv.parse_version("1.2")


class GitRepoTest(unittest.TestCase):
    """Builds a scratch repository with the real versioned files."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        for rel in ["VERSION", "CHANGELOG.md", "modules/router/CHANGELOG.md",
                    "modules/telemetry/CHANGELOG.md", *VERSIONED]:
            dst = self.tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO_ROOT / rel, dst)
        (self.tmp / "VERSION").write_text("1.0.0\n")
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "tag.gpgsign", "false")
        self.commit("chore: initial")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.tmp, check=True,
                              capture_output=True, text=True).stdout

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", msg)

    def plan(self, fallback="patch"):
        return rv.plan_release(fallback, cwd=self.tmp)


class PlanReleaseTest(GitRepoTest):
    def test_first_release_uses_version_file(self):
        p = self.plan()
        self.assertEqual((p.skip, p.version, p.previous, p.bump), (False, "1.0.0", "", "manual"))

    def test_tagged_head_is_skipped(self):
        self.git("tag", "v1.0.0")
        self.assertTrue(self.plan().skip)

    def test_old_commit_rerun_is_skipped(self):
        self.commit("fix: a")
        old = self.git("rev-parse", "HEAD").strip()
        self.commit("feat: b")
        self.git("tag", "v1.1.0")
        self.git("checkout", "-q", old)
        self.assertTrue(self.plan().skip)

    def test_conventional_bumps(self):
        self.git("tag", "v1.0.0")
        self.commit("fix: a")
        self.assertEqual(self.plan().version, "1.0.1")
        self.commit("feat(router): b")
        self.assertEqual(self.plan().version, "1.1.0")
        self.commit("refactor!: c")
        self.assertEqual(self.plan().version, "2.0.0")

    def test_non_conventional_fallback(self):
        self.git("tag", "v1.0.0")
        self.commit("Update README with badges")
        self.assertEqual(self.plan().version, "1.0.1")
        self.assertEqual(self.plan("minor").version, "1.1.0")

    def test_highest_semver_tag_is_base(self):
        self.git("tag", "v1.0.0")
        self.commit("fix: a")
        self.git("tag", "v1.0.10")
        self.git("tag", "v1.0.9")
        self.git("tag", "not-a-release")
        self.commit("fix: b")
        p = self.plan()
        self.assertEqual((p.previous, p.version), ("v1.0.10", "1.0.11"))

    def test_manual_version_override(self):
        self.git("tag", "v1.0.0")
        (self.tmp / "VERSION").write_text("3.0.0\n")
        self.commit("Bump to 3.0.0")
        p = self.plan()
        self.assertEqual((p.version, p.bump), ("3.0.0", "manual"))

    def test_existing_tag_elsewhere_fails(self):
        self.git("tag", "v1.0.0")
        self.git("checkout", "-q", "-b", "side")
        self.commit("fix: side")
        self.git("tag", "v1.0.1")
        self.git("checkout", "-q", "main")
        self.commit("fix: main")
        with self.assertRaises(SystemExit):
            self.plan()


class StampAndNotesTest(GitRepoTest):
    def test_stamp_updates_every_file(self):
        rv.stamp("2.3.4", cwd=self.tmp)
        self.assertEqual((self.tmp / "VERSION").read_text(), "2.3.4\n")
        for rel in VERSIONED:
            self.assertIn("2.3.4", (self.tmp / rel).read_text(), rel)
        self.assertIn("release-v2.3.4-", (self.tmp / "README.md").read_text())

    def test_stamp_fails_when_field_missing(self):
        (self.tmp / "modules/router/plugin.json").write_text("{}\n")
        with self.assertRaises(SystemExit):
            rv.stamp("2.3.4", cwd=self.tmp)

    def test_notes(self):
        self.git("tag", "v1.0.0")
        self.commit("feat: shiny")
        self.commit("fix(router): broken")
        self.commit("Merge pull request #9 from a/b")
        self.commit("Tidy docs")
        notes = rv.render_notes("1.1.0", "v1.0.0", cwd=self.tmp)
        self.assertIn("## Commits since v1.0.0", notes)
        self.assertIn("### Features\n\n- feat: shiny", notes)
        self.assertIn("### Fixes\n\n- fix(router): broken", notes)
        self.assertIn("### Other changes\n\n- Tidy docs", notes)
        self.assertNotIn("Merge pull request", notes)
        self.assertIn("`prompt-suite-1.1.0.zip`", notes)

    def test_changelog_section(self):
        path = self.tmp / "c.md"
        path.write_text("# C\n\n## [2.0.0] - x\n\nNew.\n\n## 1.9.0\n\nOld.\n")
        self.assertEqual(rv.changelog_section(path, "2.0.0"), "New.")
        self.assertEqual(rv.changelog_section(path, "1.9.0"), "Old.")
        self.assertIsNone(rv.changelog_section(path, "1.0.0"))
        self.assertIsNone(rv.changelog_section(path, "2.0"))


if __name__ == "__main__":
    unittest.main()
