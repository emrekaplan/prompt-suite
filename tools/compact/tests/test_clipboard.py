"""Tests for cross-platform stdlib clipboard helper."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from unittest import mock

from promptsuite_compact import clipboard


class TestClipboard(unittest.TestCase):
    def test_platform_commands_and_io(self) -> None:
        with mock.patch.object(sys, "platform", "darwin"), mock.patch("shutil.which", return_value="/usr/bin/pb"):
            self.assertEqual(clipboard._read_cmd(), ["pbpaste"])
            self.assertEqual(clipboard._write_cmd(), ["pbcopy"])

        with mock.patch.object(sys, "platform", "win32"), mock.patch.dict("os.environ", {"SystemRoot": "C:\\Win"}):
            self.assertEqual(clipboard._write_cmd(), [os.path.join("C:\\Win", "System32", "clip.exe")])

        with mock.patch.object(sys, "platform", "linux"), mock.patch(
            "shutil.which", side_effect=lambda name: "/usr/bin/xclip" if name == "xclip" else None
        ):
            self.assertEqual(clipboard._read_cmd(), ["xclip", "-selection", "clipboard", "-o"])
            self.assertEqual(clipboard._write_cmd(), ["xclip", "-selection", "clipboard", "-i"])

        with mock.patch.object(sys, "platform", "linux"), mock.patch("shutil.which", return_value=None):
            with self.assertRaises(clipboard.ClipboardError):
                clipboard.read_clipboard()
            with self.assertRaises(clipboard.ClipboardError):
                clipboard.write_clipboard("hi")

        ok_proc = subprocess.CompletedProcess(args=["pbpaste"], returncode=0, stdout="hello", stderr="")
        fail_proc = subprocess.CompletedProcess(args=["pbpaste"], returncode=1, stdout="", stderr="err")
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(
            clipboard, "_read_cmd", return_value=["pbpaste"]
        ), mock.patch("subprocess.run", return_value=ok_proc):
            self.assertEqual(clipboard.read_clipboard(), "hello")
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(
            clipboard, "_read_cmd", return_value=["pbpaste"]
        ), mock.patch("subprocess.run", return_value=fail_proc):
            with self.assertRaises(clipboard.ClipboardError):
                clipboard.read_clipboard()
        with mock.patch.object(clipboard, "_write_cmd", return_value=["pbcopy"]), mock.patch(
            "subprocess.run", return_value=ok_proc
        ):
            clipboard.write_clipboard("hi")
        with mock.patch.object(clipboard, "_write_cmd", return_value=["pbcopy"]), mock.patch(
            "subprocess.run", return_value=fail_proc
        ):
            with self.assertRaises(clipboard.ClipboardError):
                clipboard.write_clipboard("hi")
        timeout_err = subprocess.TimeoutExpired(cmd=["xclip"], timeout=3)
        with mock.patch.object(clipboard, "_read_cmd", return_value=["xclip"]), mock.patch(
            "subprocess.run", side_effect=timeout_err
        ):
            with self.assertRaises(clipboard.ClipboardError):
                clipboard.read_clipboard()
        with mock.patch.object(clipboard, "_write_cmd", return_value=["xclip"]), mock.patch(
            "subprocess.run", side_effect=timeout_err
        ):
            with self.assertRaises(clipboard.ClipboardError):
                clipboard.write_clipboard("hi")


class TestWindowsClipboard(unittest.TestCase):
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
