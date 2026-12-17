"""Tests for safe native Claude Code skill and Copilot prompt syncing."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_library import config, store, sync


class TestSync(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(
            os.environ,
            {
                "PROMPTSUITE_LIBRARY_HOME": os.path.join(self.tmp.name, "data"),
                "CLAUDE_CONFIG_DIR": os.path.join(self.tmp.name, "claude"),
                "COPILOT_HOME": os.path.join(self.tmp.name, "copilot"),
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_sync_managed_protection_prune_and_unsync(self) -> None:
        tpls = store.load_builtin_templates()[:2]  # bug-triage, code-review
        first = tpls[0]
        second = tpls[1]

        # Pre-create an unmanaged hand-authored file at Claude target for first template
        unmanaged = config.claude_skills_dir("user") / f"pl-{first.id}" / "SKILL.md"
        unmanaged.parent.mkdir(parents=True, exist_ok=True)
        unmanaged.write_text("user hand-authored skill\n", encoding="utf-8")
        self.assertFalse(sync.is_managed_file(unmanaged))
        self.assertFalse(sync.is_managed_file(Path(self.tmp.name) / "missing.md"))

        # Dry run writes nothing
        dry = sync.sync_templates(tpls, apply=False)
        self.assertEqual(len(dry["skipped_unmanaged"]), 1)
        self.assertEqual(len(dry["written"]), 3)
        self.assertFalse((config.copilot_prompts_dir("user") / f"pl-{first.id}.prompt.md").exists())

        # Apply writes managed files and leaves unmanaged untouched
        applied = sync.sync_templates(tpls, apply=True)
        self.assertEqual(len(applied["written"]), 3)
        self.assertEqual(unmanaged.read_text(encoding="utf-8"), "user hand-authored skill\n")

        claude_second = config.claude_skills_dir("user") / f"pl-{second.id}" / "SKILL.md"
        copilot_second = config.copilot_prompts_dir("user") / f"pl-{second.id}.prompt.md"
        self.assertTrue(sync.is_managed_file(claude_second))
        self.assertTrue(sync.is_managed_file(copilot_second))
        claude_text = claude_second.read_text(encoding="utf-8")
        self.assertIn("$ARGUMENTS", claude_text)
        self.assertIn("disable-model-invocation: true", claude_text)
        self.assertIn("${input:", copilot_second.read_text(encoding="utf-8"))

        # Second apply is idempotent (unchanged)
        again = sync.sync_templates(tpls, apply=True)
        self.assertEqual(len(again["unchanged"]), 3)
        self.assertEqual(len(again["written"]), 0)

        # Prune removes stale managed entries when subset shrinks
        pruned_dry = sync.sync_templates([first], apply=False, prune=True)
        self.assertEqual(len(pruned_dry["pruned"]), 2)
        pruned = sync.sync_templates([first], apply=True, prune=True)
        self.assertEqual(len(pruned["pruned"]), 2)
        self.assertFalse(claude_second.exists())
        self.assertFalse(copilot_second.exists())
        # Empty managed Claude skill directory was cleaned up
        self.assertFalse(claude_second.parent.exists())

        # Force overwrites unmanaged file when requested
        forced = sync.sync_templates([first], apply=True, force=True, copilot=False)
        self.assertEqual(forced["written"], [str(unmanaged)])
        self.assertTrue(sync.is_managed_file(unmanaged))

        # If a previously managed file is replaced by an unmanaged file, unsync skips it safely
        unmanaged.write_text("user took ownership\n", encoding="utf-8")
        copilot_first = config.copilot_prompts_dir("user") / f"pl-{first.id}.prompt.md"
        self.assertTrue(copilot_first.exists())
        # Add extra sibling in a Claude skill dir, plus project-target and missing manifest entries
        bare_tpl = store.parse_template("---\nid: bare\n---\nUse {{my_var}}.\n", scope="user", source="bare.md")
        sync.sync_templates([bare_tpl], target="project", apply=True, cwd=self.tmp.name)
        bare_claude = config.claude_skills_dir("project", self.tmp.name) / "pl-bare" / "SKILL.md"
        bare_copilot = config.copilot_prompts_dir("project", self.tmp.name) / "pl-bare.prompt.md"
        self.assertIn("${input:my_var:my var}", bare_copilot.read_text(encoding="utf-8"))
        # Sibling file keeps parent directory intact when managed SKILL.md is removed
        (bare_claude.parent / "extra.txt").write_text("keep\n", encoding="utf-8")
        # Delete copilot prompt out-of-band so prune/unsync handles missing manifest entries cleanly
        bare_copilot.unlink()
        sync.sync_templates([], target="project", claude=False, copilot=True, apply=True, prune=True, cwd=self.tmp.name)
        sync.sync_templates([], target="project", claude=False, copilot=True, apply=False, prune=True, cwd=self.tmp.name)

        # Selective unsync by client & target skips other targets/clients cleanly
        un_proj = sync.unsync_templates(claude=True, copilot=False, target="project")
        self.assertEqual(un_proj["removed"], [str(bare_claude)])
        self.assertTrue((bare_claude.parent / "extra.txt").exists())

        # Re-add a missing entry in manifest and verify unsync cleans it up
        m = sync.load_manifest()
        m["entries"][str(Path(self.tmp.name) / "gone.md")] = {"client": "copilot", "target": "user", "id": "gone"}
        sync.save_manifest(m)

        un = sync.unsync_templates()
        self.assertEqual(un["removed"], [str(copilot_first)])
        self.assertEqual(un["skipped"], [str(unmanaged)])
        self.assertTrue(unmanaged.exists())

        # Project-scope templates are refused when targeting user-global directories, but allowed for target="project"
        proj_tpl = store.parse_template("---\nid: proj-only\n---\nHello project\n", scope="project", source="p.md")
        with self.assertRaises(ValueError):
            sync.sync_templates([proj_tpl], target="user", apply=True)
        sync.sync_templates([proj_tpl], target="project", apply=True, cwd=self.tmp.name)
        self.assertTrue((config.claude_skills_dir("project", self.tmp.name) / "pl-proj-only" / "SKILL.md").is_file())

        # Corrupt manifest falls back cleanly
        config.manifest_path().write_text("[]", encoding="utf-8")
        self.assertEqual(sync.load_manifest()["entries"], {})

        with self.assertRaises(ValueError):
            sync.sync_templates([first], prefix="../bad")


if __name__ == "__main__":
    unittest.main()
