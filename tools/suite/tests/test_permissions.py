"""Tests for promptsuite.permissions (doctor's skip-permissions check)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from promptsuite import permissions


class PermissionsReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.claude = self.root / "claude"
        self.shield = self.root / "shield"
        for folder in (self.home, self.claude, self.shield):
            folder.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _report(self) -> dict:
        return permissions.report(home=self.home, claude_dir=self.claude, shield_dir=self.shield)

    def test_clean_machine_has_no_warnings(self) -> None:
        result = self._report()
        self.assertEqual(result, {"skip_permissions": "block", "warnings": []})

    def test_claude_bypass_mode_is_warned(self) -> None:
        (self.claude / "settings.json").write_text(
            json.dumps({"permissions": {"defaultMode": "bypassPermissions"}}), encoding="utf-8"
        )
        warnings = self._report()["warnings"]
        self.assertEqual(len(warnings), 1)
        self.assertIn("bypassPermissions", warnings[0])

    def test_claude_settings_with_comments_are_read(self) -> None:
        text = '{\n  // comment\n  "permissions": {"defaultMode": "bypassPermissions",},\n}\n'
        (self.claude / "settings.json").write_text(text, encoding="utf-8")
        self.assertEqual(len(self._report()["warnings"]), 1)

    def test_default_claude_mode_is_not_warned(self) -> None:
        (self.claude / "settings.json").write_text(json.dumps({"permissions": {"defaultMode": "default"}}), encoding="utf-8")
        self.assertEqual(self._report()["warnings"], [])

    def test_broken_claude_settings_are_ignored(self) -> None:
        (self.claude / "settings.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self._report()["warnings"], [])

    def test_non_object_claude_settings_are_ignored(self) -> None:
        (self.claude / "settings.json").write_text("[1, 2]", encoding="utf-8")
        self.assertEqual(self._report()["warnings"], [])

    def test_profile_with_skip_flag_is_warned_without_printing_it(self) -> None:
        (self.home / ".zshrc").write_text("alias claude-yolo='claude --dangerously-skip-permissions'\n", encoding="utf-8")
        warnings = self._report()["warnings"]
        self.assertEqual(len(warnings), 1)
        self.assertIn(".zshrc", warnings[0])
        self.assertNotIn("alias", warnings[0])

    def test_profile_without_flag_is_not_warned(self) -> None:
        (self.home / ".bashrc").write_text("export EDITOR=vim\n", encoding="utf-8")
        self.assertEqual(self._report()["warnings"], [])

    def test_shield_mode_is_read_and_validated(self) -> None:
        (self.shield / "config.json").write_text(json.dumps({"skip_permissions": "warn"}), encoding="utf-8")
        self.assertEqual(self._report()["skip_permissions"], "warn")
        (self.shield / "config.json").write_text(json.dumps({"skip_permissions": "allow"}), encoding="utf-8")
        self.assertEqual(self._report()["skip_permissions"], "block")
        (self.shield / "config.json").write_text("[]", encoding="utf-8")
        self.assertEqual(self._report()["skip_permissions"], "block")


if __name__ == "__main__":
    unittest.main()
