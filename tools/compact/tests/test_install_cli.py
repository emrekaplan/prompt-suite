"""Tests for hook installation, uninstallation, and full CLI commands."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from promptsuite_compact import cli, clipboard, config, install, store


class TestInstallAndCli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.claude_dir = os.path.join(self.tmp.name, "claude")
        self.copilot_dir = os.path.join(self.tmp.name, "copilot")
        self.data_dir = os.path.join(self.tmp.name, "data")
        self.env = mock.patch.dict(
            os.environ,
            {
                "CLAUDE_CONFIG_DIR": self.claude_dir,
                "COPILOT_HOME": self.copilot_dir,
                "PROMPTSUITE_COMPACT_HOME": self.data_dir,
                "PROMPTSUITE_COMPACT": "",
                "PROMPTSUITE_COMPACT_GUARD": "",
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def _run_cli(self, argv: list[str], stdin_text: str | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            if stdin_text is not None:
                with mock.patch.object(sys, "stdin", io.StringIO(stdin_text)):
                    rc = cli.main(argv)
            else:
                rc = cli.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_init_doctor_status_version_and_uninstall(self) -> None:
        # Before init: version & doctor report uninitialized
        rc, out, _ = self._run_cli(["--version"])
        self.assertEqual(rc, 0)
        self.assertIn("not initialized", out)
        rc, out, _ = self._run_cli(["doctor"])
        self.assertEqual(rc, 1)
        self.assertIn("not initialized", out)

        # Dry-run init
        rc, out, _ = self._run_cli(["init"])
        self.assertEqual(rc, 0)
        self.assertIn("Dry run", out)

        # Pre-existing user settings preserved with backup
        claude_settings = Path(install.claude_settings_path())
        claude_settings.parent.mkdir(parents=True, exist_ok=True)
        claude_settings.write_text(
            json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo keep"}]}]}}),
            encoding="utf-8",
        )

        # Apply init (and idempotent second apply)
        rc, out, _ = self._run_cli(["init", "--apply"])
        self.assertEqual(rc, 0)
        self.assertIn("Claude Code: added", out)
        self.assertIn("Copilot CLI: added", out)
        rc, out, _ = self._run_cli(["init", "--apply"])
        self.assertEqual(rc, 0)
        self.assertIn("already set up", out)

        # on / off / status / --info / --version / doctor
        rc, out, _ = self._run_cli(["on"])
        self.assertEqual(rc, 0)
        self.assertIn("on", out)
        rc, out, _ = self._run_cli(["doctor"])
        self.assertEqual(rc, 0)
        self.assertIn("Claude Code: ok", out)
        rc, out, _ = self._run_cli(["--version"])
        self.assertIn("(current)", out)
        rc, out, _ = self._run_cli(["--info"])
        self.assertIn("Claude Code: installed", out)
        rc, out, _ = self._run_cli(["--info", "--json"])
        info = json.loads(out)
        self.assertTrue(info["enabled"])
        rc, out, _ = self._run_cli(["off"])
        self.assertIn("off", out)
        rc, out, _ = self._run_cli([])
        self.assertEqual(rc, 0)
        self.assertIn("usage:", out)

        # Uninstall preserves Stop hook, deletes copilot file when empty
        rc, out, _ = self._run_cli(["uninstall"])
        self.assertEqual(rc, 0)
        self.assertIn("removed", out)
        self.assertFalse(Path(install.copilot_hooks_path()).exists())
        kept = json.loads(claude_settings.read_text(encoding="utf-8"))
        self.assertIn("Stop", kept["hooks"])
        self.assertNotIn("PreToolUse", kept["hooks"])

        # Second uninstall is a clean no-op
        rc, out, _ = self._run_cli(["uninstall"])
        self.assertEqual(rc, 0)
        self.assertIn("no promptsuite-compact hooks found", out)

        # Purge aborted when user doesn't type DELETE, then confirmed with --yes
        with mock.patch("builtins.input", return_value="no"):
            rc, out, _ = self._run_cli(["uninstall", "--purge"])
            self.assertIn("Purge aborted", out)
            self.assertTrue(Path(self.data_dir).exists())
        rc, out, _ = self._run_cli(["uninstall", "--purge", "--yes"])
        self.assertIn("Removed data folder", out)
        self.assertFalse(Path(self.data_dir).exists())
        rc, out, _ = self._run_cli(["uninstall", "--purge", "--yes"])
        self.assertIn("already absent", out)

    def test_install_error_paths_and_partial_status(self) -> None:
        # Invalid JSON in claude settings
        claude_settings = Path(install.claude_settings_path())
        claude_settings.parent.mkdir(parents=True, exist_ok=True)
        claude_settings.write_text("{broken", encoding="utf-8")
        rc, _, err = self._run_cli(["init", "--apply", "--claude"])
        self.assertEqual(rc, 1)
        self.assertIn("not valid JSON", err)
        rc, out, _ = self._run_cli(["doctor"])
        self.assertEqual(rc, 1)
        self.assertIn("error", out)
        rc, out, _ = self._run_cli(["--info"])
        self.assertIn("error", out)
        rc, _, err = self._run_cli(["uninstall", "--claude"])
        self.assertEqual(rc, 1)

        # Non-object JSON and bad hooks type
        claude_settings.write_text("[]", encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_claude()
        claude_settings.write_text(json.dumps({"hooks": "bad"}), encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_claude()
        claude_settings.write_text(json.dumps({"hooks": {"PreToolUse": "bad"}}), encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_claude()

        # Partial install status check (only PreToolUse installed)
        claude_settings.write_text(
            json.dumps({"hooks": {"PreToolUse": install.CLAUDE_HOOKS["hooks"]["PreToolUse"]}}),
            encoding="utf-8",
        )
        rc, out, _ = self._run_cli(["--info"])
        self.assertIn("partial", out)

        # Copilot with another hook kept when removing ours, and backup printed via CLI
        cop_path = Path(install.copilot_hooks_path())
        cop_path.parent.mkdir(parents=True, exist_ok=True)
        cop_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "hooks": {
                        "preToolUse": [{"type": "command", "exec": "other"}],
                        "other": "not-a-list",
                    },
                }
            ),
            encoding="utf-8",
        )
        rc, out, _ = self._run_cli(["init", "--apply", "--copilot"])
        self.assertEqual(rc, 0)
        self.assertIn("backup:", out)
        rc, out, _ = self._run_cli(["uninstall", "--copilot"])
        self.assertEqual(rc, 0)
        self.assertIn("backup:", out)
        self.assertTrue(cop_path.exists())

        # Remove on non-dict hooks / malformed claude groups / empty settings file
        self.assertFalse(install._is_ours("not-a-dict", "claude"))
        cop_path.write_text("", encoding="utf-8")
        self.assertEqual(install.remove_copilot(), (False, [], None))
        cop_path.write_text(json.dumps({"hooks": "bad"}), encoding="utf-8")
        self.assertEqual(install.remove_copilot(), (False, [], None))
        cop_path.write_text(json.dumps({"hooks": {"preToolUse": [{"exec": "other"}]}}), encoding="utf-8")
        self.assertEqual(install.remove_copilot(), (False, [], None))

        claude_settings.write_text(
            json.dumps(
                {
                    "hooks": {
                        "Bad": "not-a-list",
                        "PreToolUse": [
                            "not-a-dict",
                            {
                                "matcher": "Bash",
                                "hooks": [
                                    {"type": "command", "command": "other"},
                                    {"type": "command", "command": "python3", "args": ["-m", "promptsuite_compact", "hook", "claude"]},
                                ],
                            },
                        ],
                    }
                }
            ),
            encoding="utf-8",
        )
        changed, removed, _ = install.remove_claude()
        self.assertTrue(changed)
        self.assertEqual(removed, ["PreToolUse"])
        # Removing only our hooks deletes empty hooks dict cleanly
        claude_settings.write_text(json.dumps(install.CLAUDE_HOOKS), encoding="utf-8")
        changed, _, _ = install.remove_claude()
        self.assertTrue(changed)
        self.assertNotIn("hooks", json.loads(claude_settings.read_text(encoding="utf-8")))
        claude_settings.write_text(json.dumps({"hooks": "bad"}), encoding="utf-8")
        self.assertEqual(install.remove_claude(), (False, [], None))
        claude_settings.unlink()
        self.assertEqual(install.remove_claude(), (False, [], None))

        # Copilot bad JSON errors
        cop_path.write_text(json.dumps({"hooks": "bad"}), encoding="utf-8")
        self.assertEqual(len(install.copilot_missing_events()), 2)
        with self.assertRaises(install.ApplyError):
            install.apply_copilot()
        cop_path.write_text(json.dumps({"hooks": {"preToolUse": "bad"}}), encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_copilot()
        cop_path.write_text("{broken", encoding="utf-8")
        rc, _, err = self._run_cli(["init", "--apply", "--copilot"])
        self.assertEqual(rc, 1)
        rc, _, err = self._run_cli(["uninstall", "--copilot"])
        self.assertEqual(rc, 1)

        # Doctor env bypass notice
        with mock.patch.dict(os.environ, {"PROMPTSUITE_COMPACT": "0"}):
            rc, out, _ = self._run_cli(["doctor"])
            self.assertIn("PROMPTSUITE_COMPACT env var", out)

    def test_text_clip_guard_config_raw_stats_tail_and_hook(self) -> None:
        # text via args, stdin, file, diff, stats
        rc, out, err = self._run_cli(["text", "Could you please fix it in order to pass?", "--stats"])
        self.assertEqual(rc, 0)
        self.assertIn("Fix it to pass?", out)
        self.assertIn("est. tokens", err)

        rc, out, _ = self._run_cli(["text", "--diff", "--no-record"], stdin_text="Please fix it in order to pass.\n")
        self.assertEqual(rc, 0)
        self.assertIn("--- original", out)

        f = Path(self.tmp.name) / "in.txt"
        f.write_text("Could you please check `a.py`?\n", encoding="utf-8")
        rc, out, _ = self._run_cli(["text", "-f", str(f)])
        self.assertEqual(rc, 0)
        self.assertIn("Check `a.py`?", out)

        rc, _, err = self._run_cli(["text", "-f", os.path.join(self.tmp.name, "missing.txt")])
        self.assertEqual(rc, 1)

        # clip success, dry-run (without trailing newline), diff, and error paths
        with mock.patch.object(clipboard, "read_clipboard", return_value="Could you please inspect it?"), mock.patch.object(
            clipboard, "write_clipboard"
        ) as m_write:
            rc, out, err = self._run_cli(["clip"])
            self.assertEqual(rc, 0)
            self.assertIn("updated clipboard", err)
            m_write.assert_called_once()

            rc, out, _ = self._run_cli(["clip", "--dry-run", "--stats"])
            self.assertEqual(rc, 0)
            self.assertIn("Inspect it?\n", out)

            rc, out, _ = self._run_cli(["clip", "--dry-run", "--diff"])
            self.assertEqual(rc, 0)
            self.assertIn("--- clipboard-before", out)

        with mock.patch.object(clipboard, "read_clipboard", side_effect=clipboard.ClipboardError("no tool")):
            rc, _, err = self._run_cli(["clip"])
            self.assertEqual(rc, 1)
        with mock.patch.object(clipboard, "read_clipboard", return_value="hi"), mock.patch.object(
            clipboard, "write_clipboard", side_effect=clipboard.ClipboardError("fail write")
        ):
            rc, _, err = self._run_cli(["clip"])
            self.assertEqual(rc, 1)

        # guard & ste status reject mutating flags
        rc, out, _ = self._run_cli(["guard", "on", "--max-tokens", "1500", "--copy", "--preset", "safe"])
        self.assertEqual(rc, 0)
        self.assertIn("Guardrail: on", out)
        rc, out, _ = self._run_cli(["guard", "off", "--no-copy"])
        self.assertEqual(rc, 0)
        self.assertIn("copy=False", out)
        rc, _, _ = self._run_cli(["guard", "--max-tokens", "0"])
        self.assertEqual(rc, 2)
        rc, _, err = self._run_cli(["guard", "status", "--max-tokens", "999"])
        self.assertEqual(rc, 2)
        self.assertIn("does not accept", err)
        self.assertEqual(config.load_config()["guard"]["max_tokens"], 1500)
        rc, out, _ = self._run_cli(["guard", "status"])
        self.assertEqual(rc, 0)
        self.assertIn("Guardrail:", out)
        rc, _, err = self._run_cli(["ste", "status", "--model", "opus"])
        self.assertEqual(rc, 2)
        self.assertIn("does not accept", err)
        rc, out, _ = self._run_cli(["ste", "status"])
        self.assertEqual(rc, 0)
        self.assertIn("STE:", out)

        # config CLI
        rc, out, _ = self._run_cli(["config", "show"])
        self.assertEqual(rc, 0)
        rc, out, _ = self._run_cli(["config", "preset", "safe"])
        self.assertIn("safe", out)
        rc, out, _ = self._run_cli(["config", "max-lines", "90"])
        self.assertIn("90", out)
        rc, _, _ = self._run_cli(["config", "max-lines", "0"])
        self.assertEqual(rc, 2)
        rc, out, _ = self._run_cli(["config", "disable", "git diff"])
        self.assertIn("git diff", out)
        rc, out, _ = self._run_cli(["config", "enable", "git diff"])
        self.assertIn("(none)", out)
        rc, out, _ = self._run_cli(["config", "repo", "empty-repo"])
        self.assertEqual(rc, 0)
        rc, out, _ = self._run_cli(["config", "repo", "demo", "--on", "--preset", "aggressive", "--max-lines", "60", "--disable", "ls"])
        self.assertEqual(rc, 0)
        self.assertIn('"demo"', out)
        rc, _, _ = self._run_cli(["config", "repo", "demo", "--off", "--max-lines", "0"])
        self.assertEqual(rc, 2)
        rc, out, _ = self._run_cli(["config", "repo", "demo", "--clear"])
        self.assertIn("Cleared", out)

        # raw CLI (empty, populated without newline, missing)
        rc, out, _ = self._run_cli(["raw", "--list"])
        self.assertIn("No saved failure outputs", out)
        rc, _, _ = self._run_cli(["raw"])
        self.assertEqual(rc, 1)
        rid = store.save_failure_raw("pytest", 1, "boom")
        rc, out, _ = self._run_cli(["raw", "--list"])
        self.assertIn(rid, out)
        rc, out, _ = self._run_cli(["raw", rid])
        self.assertTrue(out.endswith("boom\n"))

        # run (passing + failing to produce raw_id in tail), stats, tail, hook via CLI
        rc, out, _ = self._run_cli(["run", "--", sys.executable, "-c", "print('hello')"])
        self.assertEqual(rc, 0)
        self.assertIn("hello", out)
        rc, out, _ = self._run_cli(
            ["run", "--", sys.executable, "-c", "import sys; [print('x') for _ in range(5)]; sys.exit(2)"]
        )
        self.assertEqual(rc, 2)

        rc, out, _ = self._run_cli(["stats", "--days", "7", "--by", "surface"])
        self.assertEqual(rc, 0)
        self.assertIn("tool", out)
        rc, out, _ = self._run_cli(["stats", "--json"])
        self.assertGreaterEqual(json.loads(out)["runs"], 1)

        rc, out, _ = self._run_cli(["tail", "-n", "5"])
        self.assertEqual(rc, 0)
        self.assertIn("raw=", out)
        rc, out, _ = self._run_cli(["tail", "--json"])
        self.assertGreaterEqual(len(json.loads(out)), 1)

        # _read_json on directory raises ApplyError; _claude_has_event ignores non-dict group
        with self.assertRaises(install.ApplyError):
            install._read_json(self.tmp.name)
        self.assertFalse(install._claude_has_event({"hooks": {"PreToolUse": ["bad"]}}, "PreToolUse"))

        # Empty tail when DB absent
        config.db_path().unlink()
        rc, out, _ = self._run_cli(["tail"])
        self.assertIn("No compaction events", out)

        # Hook fast path
        rc, _, _ = self._run_cli(["hook", "claude"], stdin_text="{}")
        self.assertEqual(rc, 0)

    def test_apply_claude_upgrades_timeout_and_skips_malformed(self) -> None:
        claude_settings = Path(install.claude_settings_path())
        claude_settings.parent.mkdir(parents=True, exist_ok=True)
        claude_settings.write_text(
            json.dumps(
                {
                    "hooks": {
                        "PreToolUse": install.CLAUDE_HOOKS["hooks"]["PreToolUse"],
                        "UserPromptSubmit": [
                            "not-a-dict",
                            {
                                "matcher": "*",
                                "hooks": [
                                    "not-a-dict",
                                    {"type": "command", "command": "python3 -m promptsuite_compact hook claude", "timeout": 5},
                                    {"type": "command", "command": "python3 -m promptsuite_compact hook claude", "timeout": "bad"},
                                    {"type": "command", "command": "python3 -m promptsuite_compact hook claude", "timeout": 60},
                                ],
                            },
                        ],
                    }
                }
            ),
            encoding="utf-8",
        )
        changed, added, backup = install.apply_claude()
        self.assertTrue(changed)
        self.assertEqual(added, ["UserPromptSubmit"])
        self.assertIsNotNone(backup)
        if os.name != "nt":
            import stat

            assert backup is not None
            self.assertEqual(stat.S_IMODE(Path(backup).stat().st_mode), 0o600)
        updated = json.loads(claude_settings.read_text(encoding="utf-8"))
        self.assertEqual(updated["hooks"]["UserPromptSubmit"][1]["hooks"][1]["timeout"], 30)
        self.assertEqual(updated["hooks"]["UserPromptSubmit"][1]["hooks"][2]["timeout"], 30)
        self.assertEqual(updated["hooks"]["UserPromptSubmit"][1]["hooks"][3]["timeout"], 60)
        self.assertEqual(install.apply_claude(), (False, [], None))

    def test_purge_refuses_unsafe_targets(self) -> None:
        self.assertIsNotNone(config.unsafe_purge_reason(Path("/")))
        self.assertIsNotNone(config.unsafe_purge_reason(Path(tempfile.gettempdir())))
        link = Path(self.tmp.name) / "symdata"
        link.symlink_to(Path(self.tmp.name))
        self.assertIsNotNone(config.unsafe_purge_reason(link))
        home_dir = Path(self.tmp.name) / "fakehome"
        home_dir.mkdir()
        (home_dir / "keep.txt").write_text("ok", encoding="utf-8")
        with mock.patch.dict(os.environ, {"PROMPTSUITE_COMPACT_HOME": str(home_dir)}), mock.patch.object(
            Path, "home", return_value=home_dir
        ):
            rc, _, err = self._run_cli(["uninstall", "--purge", "--yes"])
        self.assertEqual(rc, 1)
        self.assertIn("refusing", err)
        self.assertTrue((home_dir / "keep.txt").is_file())


if __name__ == "__main__":
    unittest.main()
