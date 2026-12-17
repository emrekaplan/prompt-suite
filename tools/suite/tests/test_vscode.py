"""Tests for the read-only VS Code check used by `doctor` (Windows, macOS and Linux paths)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from promptsuite import ops, vscode


class TestUserSettingsPath(unittest.TestCase):
    def test_windows_uses_appdata(self) -> None:
        p = vscode.user_settings_path("win32", {"APPDATA": "C:\\Users\\e\\AppData\\Roaming"}, home="C:\\Users\\e")
        self.assertEqual(p, Path("C:\\Users\\e\\AppData\\Roaming") / "Code" / "User" / "settings.json")

    def test_windows_falls_back_to_home(self) -> None:
        p = vscode.user_settings_path("win32", {}, home="/h")
        self.assertEqual(p, Path("/h") / "AppData" / "Roaming" / "Code" / "User" / "settings.json")

    def test_macos_application_support(self) -> None:
        p = vscode.user_settings_path("darwin", {}, home="/Users/e")
        self.assertEqual(p, Path("/Users/e") / "Library" / "Application Support" / "Code" / "User" / "settings.json")

    def test_linux_xdg_and_default(self) -> None:
        self.assertEqual(
            vscode.user_settings_path("linux", {"XDG_CONFIG_HOME": "/x"}, home="/h"),
            Path("/x") / "Code" / "User" / "settings.json",
        )
        self.assertEqual(
            vscode.user_settings_path("linux", {}, home="/h"), Path("/h") / ".config" / "Code" / "User" / "settings.json"
        )

    def test_defaults_use_running_platform(self) -> None:
        p = vscode.user_settings_path()
        self.assertEqual(p.parts[-3:], ("Code", "User", "settings.json"))


class TestStripJsonc(unittest.TestCase):
    def test_comments_and_trailing_commas_removed(self) -> None:
        text = '{\n // line\n "a": 1, /* block */\n "b": [1, 2,],\n}\n'
        self.assertEqual(json.loads(vscode.strip_jsonc(text)), {"a": 1, "b": [1, 2]})

    def test_comment_markers_inside_strings_are_kept(self) -> None:
        text = '{"url": "https://x//y", "esc": "a\\"//b", "c": "/*no*/"}'
        self.assertEqual(json.loads(vscode.strip_jsonc(text)), {"url": "https://x//y", "esc": 'a"//b', "c": "/*no*/"})

    def test_unterminated_block_comment_ends_input(self) -> None:
        self.assertEqual(json.loads(vscode.strip_jsonc('{"a": 1} /* open')), {"a": 1})


class TestReport(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.cop = self.root / "copilot"
        self.cla = self.root / "claude"
        self.settings = vscode.user_settings_path("linux", {}, home=self.home)

    def _report(self, **kw: object) -> dict:
        args = {
            "env": {},
            "platform": "linux",
            "home": self.home,
            "copilot_home": self.cop,
            "claude_dir": self.cla,
            "which": lambda _name: None,
        }
        args.update(kw)
        return vscode.report(**args)  # type: ignore[arg-type]

    def _write_settings(self, text: str) -> None:
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text(text, encoding="utf-8")

    def test_nothing_installed_reports_missing_and_hooks_hint(self) -> None:
        r = self._report()
        self.assertEqual(r["settings"], "missing")
        self.assertEqual(r["keys"], {k: None for k in vscode.WATCHED_KEYS})
        self.assertEqual(r["copilot_hook_files"], [])
        self.assertFalse(r["claude_hooks_shared"])
        self.assertFalse(r["code_cli"])
        self.assertEqual(r["warnings"], [])
        self.assertTrue(any("init --apply --copilot" in h for h in r["hints"]))
        self.assertFalse(any(vscode.OTEL_KEY in h for h in r["hints"]))

    def test_telemetry_without_otel_key_prints_snippet(self) -> None:
        r = self._report(telemetry_installed=True)
        otel = [h for h in r["hints"] if vscode.OTEL_KEY in h]
        self.assertEqual(len(otel), 1)
        self.assertIn("vscode.jsonl", otel[0])

    def test_present_otel_key_and_hook_files_are_reported(self) -> None:
        self._write_settings(
            '{\n  // Copilot\n  "chat.useHooks": true,\n  "%s": "/x/vscode.jsonl",\n}\n' % vscode.OTEL_KEY
        )
        (self.cop / "hooks").mkdir(parents=True)
        (self.cop / "hooks" / "promptsuite_shield.json").write_text("{}", encoding="utf-8")
        (self.cop / "hooks" / "other.json").write_text("{}", encoding="utf-8")
        (self.cla).mkdir(parents=True)
        (self.cla / "settings.json").write_text('{"hooks": {"x": "promptsuite_shield"}}', encoding="utf-8")
        r = self._report(telemetry_installed=True, which=lambda _n: "/usr/bin/code")
        self.assertEqual(r["settings"], "ok")
        self.assertIs(r["keys"]["chat.useHooks"], True)
        self.assertIsNone(r["keys"]["chat.hooks.showWarnings"])
        self.assertEqual(r["keys"][vscode.OTEL_KEY], "/x/vscode.jsonl")
        self.assertEqual(r["copilot_hook_files"], ["promptsuite_shield.json"])
        self.assertTrue(r["claude_hooks_shared"])
        self.assertTrue(r["code_cli"])
        self.assertEqual(r["hints"], [])

    def test_invalid_json_warns_and_never_writes(self) -> None:
        self._write_settings('{"chat.useHooks": tru')
        before = self.settings.read_bytes()
        r = self._report()
        self.assertEqual(r["settings"], "invalid")
        self.assertTrue(any("could not be read" in w for w in r["warnings"]))
        self.assertEqual(self.settings.read_bytes(), before)

    def test_non_object_top_level_is_invalid(self) -> None:
        self._write_settings("[1, 2]")
        r = self._report()
        self.assertEqual(r["settings"], "invalid")
        self.assertEqual(r["error"], "top level is not a JSON object")

    def test_unreadable_settings_path_warns(self) -> None:
        self.settings.mkdir(parents=True)  # a directory where the file should be
        r = self._report()
        self.assertEqual(r["settings"], "unreadable")
        self.assertTrue(any("could not be read" in w for w in r["warnings"]))

    def test_doctor_includes_vscode_section(self) -> None:
        _, data = ops.run_doctor([])
        self.assertIn("vscode", data)
        self.assertIn("settings_path", data["vscode"])
        self.assertIn("keys", data["vscode"])


if __name__ == "__main__":
    unittest.main()
