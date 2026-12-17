"""Tests for promptsuite_shield.install, promptsuite_shield.clipboard, and promptsuite_shield.cli."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_shield import cli, clipboard, config, install


class InstallCliClipboardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "shield-home"
        self.claude_dir = Path(self.tmp.name) / "claude"
        self.copilot_dir = Path(self.tmp.name) / "copilot"
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "PROMPTSUITE_SHIELD_HOME": str(self.home),
                "CLAUDE_CONFIG_DIR": str(self.claude_dir),
                "COPILOT_HOME": str(self.copilot_dir),
            },
            clear=False,
        )
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        os.environ.pop("PROMPTSUITE_SHIELD", None)

    def _run_cli(self, argv: list[str], stdin_text: str = "") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            mock.patch("sys.stdin", io.StringIO(stdin_text)),
        ):
            rc = cli.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_install_and_uninstall_preserve_existing_hooks_and_reject_bad_json(self) -> None:
        # Missing files -> uninstall no-op
        self.assertEqual(install.uninstall_claude(), (False, [], None))
        self.assertEqual(install.uninstall_copilot(), (False, [], None))
        self.assertFalse(install.purge_data())

        # Existing user hook preserved
        self.claude_dir.mkdir(parents=True)
        c_path = Path(install.claude_settings_path())
        c_path.write_text(
            json.dumps({"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "echo keep"}]}]}}),
            encoding="utf-8",
        )
        changed, added, backup = install.apply_claude()
        self.assertTrue(changed)
        self.assertEqual(set(added), {"UserPromptSubmit", "PreToolUse"})
        self.assertIsNotNone(backup)
        if os.name != "nt":
            import stat

            assert backup is not None
            self.assertEqual(stat.S_IMODE(Path(backup).stat().st_mode), 0o600)
        # Idempotent second apply
        self.assertEqual(install.apply_claude(), (False, [], None))
        self.assertEqual(install.claude_missing_events(), [])

        changed_g, added_g, _ = install.apply_copilot()
        self.assertTrue(changed_g)
        self.assertEqual(set(added_g), {"userPromptSubmitted", "preToolUse"})
        self.assertEqual(install.apply_copilot(), (False, [], None))
        self.assertEqual(install.copilot_missing_events(), [])

        # Uninstall removes only ours
        u_c, rem_c, _ = install.uninstall_claude()
        self.assertTrue(u_c)
        self.assertEqual(set(rem_c), {"UserPromptSubmit", "PreToolUse"})
        left = json.loads(c_path.read_text(encoding="utf-8"))
        self.assertEqual(left["hooks"], {"PreToolUse": [{"hooks": [{"type": "command", "command": "echo keep"}]}]})
        self.assertEqual(install.uninstall_claude(), (False, [], None))

        # Copilot with extra hook kept vs empty deleted
        g_path = Path(install.copilot_hooks_path())
        g_data = json.loads(g_path.read_text(encoding="utf-8"))
        g_data["hooks"]["preToolUse"].append({"type": "command", "exec": "other"})
        g_path.write_text(json.dumps(g_data), encoding="utf-8")
        u_g, rem_g, _ = install.uninstall_copilot()
        self.assertTrue(u_g)
        self.assertTrue(g_path.exists())
        self.assertEqual(install.uninstall_copilot(), (False, [], None))

        # Re-apply and clean delete when empty
        g_path.unlink()
        install.apply_copilot()
        install.uninstall_copilot()
        self.assertFalse(g_path.exists())

        # Corrupt / non-object JSON raises ApplyError
        c_path.write_text("{bad", encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_claude()
        c_path.write_text("[]", encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_claude()
        c_path.write_text(json.dumps({"hooks": "not-a-dict"}), encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_claude()
        c_path.write_text(json.dumps({"hooks": {"PreToolUse": "not-a-list"}}), encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_claude()

        g_path.parent.mkdir(parents=True, exist_ok=True)
        g_path.write_text(json.dumps({"hooks": "bad"}), encoding="utf-8")
        self.assertEqual(len(install.copilot_missing_events()), 2)
        with self.assertRaises(install.ApplyError):
            install.apply_copilot()
        g_path.write_text(json.dumps({"hooks": {"preToolUse": "bad"}}), encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_copilot()

        # Empty file treated as None
        c_path.write_text("   ", encoding="utf-8")
        self.assertEqual(install.uninstall_claude(), (False, [], None))
        self.assertTrue(install.apply_claude()[0])

        # Clean uninstall removes empty hooks dict
        install.uninstall_claude()
        self.assertNotIn("hooks", json.loads(c_path.read_text(encoding="utf-8")))

        # Extra install edge cases: non-dict entries, missing hooks key, OSError read, copilot existing list merge
        self.assertFalse(install._is_ours("not-a-dict", "claude"))
        c_path.write_text(json.dumps({"hooks": {"PreToolUse": ["str-entry", {"hooks": "bad"}]}}), encoding="utf-8")
        self.assertFalse(install._claude_has_event({"hooks": {"PreToolUse": "bad"}}, "PreToolUse"))
        self.assertTrue(install.apply_claude()[0])
        self.assertTrue(install.uninstall_claude()[0])

        g_path.write_text(json.dumps({"version": 1}), encoding="utf-8")
        self.assertTrue(install.apply_copilot()[0])
        g_data = json.loads(g_path.read_text(encoding="utf-8"))
        g_data["hooks"]["preToolUse"] = [{"type": "command", "exec": "other"}]
        g_data["hooks"]["extra"] = "not-a-list"
        g_path.write_text(json.dumps(g_data), encoding="utf-8")
        self.assertTrue(install.apply_copilot()[0])
        self.assertTrue(install.uninstall_copilot()[0])

        g_path.write_text(json.dumps({"version": 1}), encoding="utf-8")
        self.assertEqual(install.uninstall_copilot(), (False, [], None))

        with mock.patch("builtins.open", side_effect=OSError("perm denied")):
            with self.assertRaises(install.ApplyError):
                install._read_json(str(c_path))

    def test_clipboard_helpers(self) -> None:
        with mock.patch.object(clipboard.sys, "platform", "darwin"), mock.patch("shutil.which", return_value="/usr/bin/pb"):
            self.assertEqual(clipboard._read_cmd(), ["pbpaste"])
            self.assertEqual(clipboard._write_cmd(), ["pbcopy"])
        with mock.patch.object(clipboard.sys, "platform", "win32"), mock.patch.dict(os.environ, {"SystemRoot": "C:\\Win"}):
            self.assertEqual(clipboard._write_cmd(), [os.path.join("C:\\Win", "System32", "clip.exe")])
        with mock.patch.object(clipboard.sys, "platform", "linux"), mock.patch(
            "shutil.which", side_effect=lambda name: "/usr/bin/xclip" if name == "xclip" else None
        ):
            self.assertEqual(clipboard._read_cmd(), ["xclip", "-selection", "clipboard", "-o"])
            self.assertEqual(clipboard._write_cmd(), ["xclip", "-selection", "clipboard", "-i"])
        with mock.patch.object(clipboard.sys, "platform", "linux"), mock.patch("shutil.which", return_value=None):
            self.assertIsNone(clipboard._read_cmd())
            self.assertIsNone(clipboard._write_cmd())
            with self.assertRaises(clipboard.ClipboardError):
                clipboard.read_clipboard()
            with self.assertRaises(clipboard.ClipboardError):
                clipboard.write_clipboard("x")

        with mock.patch.object(clipboard.sys, "platform", "darwin"), mock.patch.object(
            clipboard, "_read_cmd", return_value=["pbpaste"]
        ), mock.patch.object(clipboard, "_write_cmd", return_value=["pbcopy"]):
            with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess(["pbpaste"], 0, "ok", "")):
                self.assertEqual(clipboard.read_clipboard(), "ok")
            with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess(["pbpaste"], 1, "", "err")):
                with self.assertRaises(clipboard.ClipboardError):
                    clipboard.read_clipboard()
            with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["pbpaste"], 3)):
                with self.assertRaises(clipboard.ClipboardError):
                    clipboard.read_clipboard()
            with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess(["pbcopy"], 0, "", "")):
                clipboard.write_clipboard("hi")
            with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess(["pbcopy"], 1, "", "err")):
                with self.assertRaises(clipboard.ClipboardError):
                    clipboard.write_clipboard("hi")
            with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["pbcopy"], 3)):
                with self.assertRaises(clipboard.ClipboardError):
                    clipboard.write_clipboard("hi")

    def test_cli_full_lifecycle(self) -> None:
        # Help, version, info, empty stats/tail, doctor with missing/corrupt hooks & errors
        rc, out, _ = self._run_cli([])
        self.assertEqual(rc, 0)
        self.assertIn("promptsuite-shield", out)
        for flag in ("--version", "-V"):
            rc, out, _ = self._run_cli([flag])
            self.assertEqual(rc, 0)
            self.assertIn("promptsuite-shield ", out)
        rc, out, _ = self._run_cli(["--info", "--json"])
        self.assertEqual(rc, 0)
        self.assertIn("data_dir", json.loads(out))
        self.assertIn("(no events)", self._run_cli(["stats"])[1])
        self.assertIn("No events", self._run_cli(["tail"])[1])

        # Doctor catches missing hooks, corrupt JSON, and logged errors
        self.assertEqual(self._run_cli(["doctor"])[0], 1)
        self.claude_dir.mkdir(parents=True, exist_ok=True)
        Path(install.claude_settings_path()).write_text("{bad", encoding="utf-8")
        Path(install.copilot_hooks_path()).parent.mkdir(parents=True, exist_ok=True)
        Path(install.copilot_hooks_path()).write_text("{bad", encoding="utf-8")
        config.ensure_data_dir()
        config.errors_log_path().write_text("2026-12-12T00:00:00Z [test] err\n", encoding="utf-8")
        rc, out, _ = self._run_cli(["doctor", "--json"])
        self.assertEqual(rc, 1)
        doc_data = json.loads(out)
        self.assertGreaterEqual(len(doc_data["issues"]), 3)
        Path(install.claude_settings_path()).unlink()
        Path(install.copilot_hooks_path()).unlink()
        config.errors_log_path().unlink()

        # init dry-run & --apply
        rc, out, _ = self._run_cli(["init"])
        self.assertEqual(rc, 0)
        self.assertIn("Dry run", out)
        rc, out, _ = self._run_cli(["init", "--apply"])
        self.assertEqual(rc, 0)
        self.assertIn("Claude Code: added", out)
        rc, out, _ = self._run_cli(["init", "--apply"])
        self.assertIn("already set up", out)

        # on / off / status / doctor
        self.assertEqual(self._run_cli(["on"])[0], 0)
        self.assertEqual(self._run_cli(["status"])[0], 0)
        rc, out, _ = self._run_cli(["doctor"])
        self.assertEqual(rc, 0)
        self.assertIn("Doctor: OK", out)
        rc, out, _ = self._run_cli(["doctor", "--json"])
        self.assertTrue(json.loads(out)["ok"])
        # A hook whose interpreter no longer exists fails at process creation (Windows 0x80070002).
        path = install.claude_settings_path()
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        for groups in data["hooks"].values():
            for g in groups:
                for h in g["hooks"]:
                    h["command"] = os.path.join(tempfile.gettempdir(), "gone", "python")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        rc, out, _ = self._run_cli(["doctor"])
        self.assertEqual(rc, 1)
        self.assertIn("interpreter not found", out)
        self.assertEqual(self._run_cli(["init", "--apply"])[0], 0)

        # scan (stdin, file, --preset, --json, --sarif, --staged) & redact & clip
        rc, out, _ = self._run_cli(["scan", "--preset", "safe"], stdin_text="ssn 123-45-6789")
        self.assertEqual(rc, 0)
        with mock.patch("promptsuite_shield.scan.scan_staged", return_value=([], 0)):
            self.assertEqual(self._run_cli(["scan", "--staged"])[0], 0)
        rc, out, _ = self._run_cli(["scan", "--json"], stdin_text="key AKIAIOSFODNN7EXAMPLE")
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["total"], 1)
        rc, out, _ = self._run_cli(["scan", "--sarif"], stdin_text="key AKIAIOSFODNN7EXAMPLE")
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["version"], "2.1.0")

        sample = Path(self.tmp.name) / "sample.txt"
        sample.write_text("AKIAIOSFODNN7EXAMPLE\n", encoding="utf-8")
        out_file = Path(self.tmp.name) / "clean.txt"
        self.assertEqual(self._run_cli(["scan", str(sample)])[0], 1)
        rc, _, err = self._run_cli(["redact", str(sample), "-o", str(out_file), "--stats"])
        self.assertEqual(rc, 0)
        self.assertIn("Redacted 1", err)
        self.assertEqual(out_file.read_text(encoding="utf-8").strip(), "[REDACTED:AWS_KEY:1]")
        rc, out, _ = self._run_cli(["redact"], stdin_text="AKIAIOSFODNN7EXAMPLE")
        self.assertEqual(out, "[REDACTED:AWS_KEY:1]")

        with mock.patch.object(clipboard, "read_clipboard", return_value="AKIAIOSFODNN7EXAMPLE"), mock.patch.object(
            clipboard, "write_clipboard"
        ) as m_write:
            rc, out, _ = self._run_cli(["clip", "--dry-run"])
            self.assertEqual(rc, 0)
            self.assertEqual(out, "[REDACTED:AWS_KEY:1]")
            m_write.assert_not_called()
            rc, out, _ = self._run_cli(["clip"])
            self.assertEqual(rc, 0)
            m_write.assert_called_once_with("[REDACTED:AWS_KEY:1]")

        # config subcommands
        for cmd in (
            ["config", "show"],
            ["config", "preset", "strict"],
            ["config", "tool-action", "deny"],
            ["config", "fail-closed", "on"],
            ["config", "copy", "on"],
            ["config", "surface", "tools", "off"],
            ["config", "category", "pii_extended", "on"],
            ["config", "category", "pii_extended", "default"],
            ["config", "disable", "us_ssn"],
            ["config", "enable", "us_ssn"],
            ["config", "rule-action", "cmd_rm_rf_root", "deny"],
            ["config", "rule-action", "cmd_rm_rf_root", "default"],
            ["config", "repo", "demo", "--off", "--preset", "safe", "--tool-action", "ask"],
            ["config", "repo", "demo", "--on"],
            ["config", "repo", "demo", "--clear"],
        ):
            self.assertEqual(self._run_cli(cmd)[0], 0, msg=f"failed {cmd}")

        # rules subcommands (with some rules inactive under safe preset)
        self.assertEqual(self._run_cli(["config", "preset", "safe"])[0], 0)
        self.assertEqual(self._run_cli(["rules", "list"])[0], 0)
        self.assertEqual(self._run_cli(["rules", "list", "--all", "--json"])[0], 0)
        self.assertEqual(self._run_cli(["config", "preset", "balanced"])[0], 0)
        self.assertEqual(self._run_cli(["rules", "add", "bad", "--pattern", "["])[0], 2)
        self.assertEqual(self._run_cli(["rules", "add", "corp", "--pattern", "CORP_[0-9]+"])[0], 0)
        self.assertEqual(self._run_cli(["rules", "remove", "corp"])[0], 0)
        self.assertEqual(self._run_cli(["rules", "remove", "missing"])[0], 1)

        # allow subcommands (both global and repo-scoped)
        self.assertEqual(self._run_cli(["allow", "list"])[0], 0)
        self.assertEqual(self._run_cli(["allow", "list", "--json"])[0], 0)
        self.assertEqual(self._run_cli(["allow", "add"])[0], 2)
        self.assertEqual(self._run_cli(["allow", "add", "--pattern", "["])[0], 2)
        self.assertEqual(self._run_cli(["allow", "add", "--fingerprint", "global123"])[0], 0)
        self.assertEqual(self._run_cli(["allow", "remove", "--fingerprint", "global123"])[0], 0)
        self.assertEqual(
            self._run_cli(
                [
                    "allow",
                    "add",
                    "--fingerprint",
                    "abc123",
                    "--rule",
                    "us_ssn",
                    "--path",
                    "tests/*",
                    "--pattern",
                    "foo",
                    "--repo",
                    "demo",
                ]
            )[0],
            0,
        )
        self.assertEqual(self._run_cli(["allow", "list", "--repo", "demo"])[0], 0)
        self.assertEqual(self._run_cli(["allow", "remove", "--fingerprint", "abc123", "--repo", "demo"])[0], 0)

        # hook via CLI + stats + tail + prune
        self.assertEqual(self._run_cli(["config", "surface", "tools", "on"])[0], 0)
        self.assertEqual(self._run_cli(["on"])[0], 0)
        rc, out, _ = self._run_cli(
            ["hook", "claude"],
            stdin_text=json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "AKIAIOSFODNN7EXAMPLE"}),
        )
        self.assertEqual(rc, 0)
        self.assertIn("block", out)

        self.assertEqual(self._run_cli(["stats", "--days", "0"])[0], 2)
        rc, out, _ = self._run_cli(["stats", "--days", "7", "--by", "rule"])
        self.assertEqual(rc, 0)
        self.assertIn("aws_access_key", out)
        self.assertEqual(self._run_cli(["stats", "--json"])[0], 0)
        self.assertEqual(self._run_cli(["tail", "-n", "5"])[0], 0)
        self.assertEqual(self._run_cli(["tail", "--json"])[0], 0)
        self.assertEqual(self._run_cli(["prune", "--older-than", "-1"])[0], 2)
        rc, out, _ = self._run_cli(["prune", "--older-than", "30", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("Would prune", out)
        self.assertEqual(self._run_cli(["prune", "--older-than", "30"])[0], 0)
        with self.assertRaises(SystemExit):
            self._run_cli(["prune", "--days", "30"])
        self.assertEqual(self._run_cli(["off"])[0], 0)

        # Error handling in CLI
        self.assertEqual(self._run_cli(["scan", str(Path(self.tmp.name) / "nope.txt")])[0], 1)

        # Uninstall with aborted purge, then --purge --yes
        with mock.patch("builtins.input", return_value="no"):
            rc, out, _ = self._run_cli(["uninstall", "--purge"])
            self.assertEqual(rc, 0)
            self.assertIn("Purge aborted", out)
        self.assertTrue(config.data_dir().exists())
        rc, out, _ = self._run_cli(["uninstall", "--purge", "--yes"])
        self.assertEqual(rc, 0)
        self.assertFalse(config.data_dir().exists())
        # Second purge when data dir already gone
        self.assertEqual(self._run_cli(["uninstall", "--purge", "--yes"])[0], 0)

        # Unsafe purge targets (root, temp dir, symlink, home dir, and CLI error path)
        self.assertIsNotNone(config.unsafe_purge_reason(Path("/")))
        self.assertIsNotNone(config.unsafe_purge_reason(Path(tempfile.gettempdir())))
        link = Path(self.tmp.name) / "symshield"
        link.symlink_to(Path(self.tmp.name))
        self.assertIsNotNone(config.unsafe_purge_reason(link))
        home_dir = Path(self.tmp.name) / "fakehome"
        home_dir.mkdir()
        (home_dir / "keep.txt").write_text("ok", encoding="utf-8")
        with mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD_HOME": str(home_dir)}), mock.patch.object(
            Path, "home", return_value=home_dir
        ):
            with self.assertRaises(install.ApplyError):
                install.purge_data()
            rc, _, err = self._run_cli(["uninstall", "--purge", "--yes"])
            self.assertEqual(rc, 1)
            self.assertIn("refusing", err)
        with mock.patch.object(install, "purge_data", side_effect=install.ApplyError("blocked")):
            rc, _, err = self._run_cli(["uninstall", "--purge", "--yes"])
            self.assertEqual(rc, 1)
            self.assertIn("blocked", err)
        self.assertTrue((home_dir / "keep.txt").is_file())


class TestWindowsClipboardShield(unittest.TestCase):
    def test_clip_exe_fallbacks(self) -> None:
        with mock.patch.dict("os.environ", {"SystemRoot": "", "WINDIR": ""}):
            self.assertTrue(clipboard._clip_exe().endswith("clip.exe"))
        with mock.patch.dict("os.environ", {"SystemRoot": "", "WINDIR": "D:\\W"}):
            self.assertIn("D:", clipboard._clip_exe())

    def test_read_uses_tkinter_not_subprocess(self) -> None:
        fake_root = mock.Mock()
        fake_root.clipboard_get.return_value = "hello"
        fake_tk = mock.Mock(Tk=mock.Mock(return_value=fake_root), TclError=RuntimeError)
        with mock.patch.object(sys, "platform", "win32"), mock.patch.dict(sys.modules, {"tkinter": fake_tk}), mock.patch(
            "subprocess.run"
        ) as run:
            self.assertEqual(clipboard.read_clipboard(), "hello")
            run.assert_not_called()
        fake_root.destroy.assert_called_once()

    def test_read_errors(self) -> None:
        fake_root = mock.Mock()
        fake_root.clipboard_get.side_effect = RuntimeError("empty")
        fake_tk = mock.Mock(Tk=mock.Mock(return_value=fake_root), TclError=RuntimeError)
        with mock.patch.object(sys, "platform", "win32"), mock.patch.dict(sys.modules, {"tkinter": fake_tk}):
            with self.assertRaises(clipboard.ClipboardError):
                clipboard.read_clipboard()
        with mock.patch.object(sys, "platform", "win32"), mock.patch.dict(sys.modules, {"tkinter": None}):
            with self.assertRaises(clipboard.ClipboardError):
                clipboard.read_clipboard()


if __name__ == "__main__":
    unittest.main()
