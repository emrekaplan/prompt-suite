"""Tests for cross-platform stdlib clipboard helper."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from unittest import mock

from prompt_compact import clipboard


class TestClipboard(unittest.TestCase):
    def test_platform_commands_and_io(self) -> None:
        with mock.patch.object(sys, "platform", "darwin"), mock.patch("shutil.which", return_value="/usr/bin/pb"):
            self.assertEqual(clipboard._read_cmd(), ["pbpaste"])
            self.assertEqual(clipboard._write_cmd(), ["pbcopy"])

        with mock.patch.object(sys, "platform", "win32"), mock.patch.dict("os.environ", {}, clear=False):
            os.environ.pop("PROMPT_CLIPBOARD_WINDOWS", None)
            self.assertIsNone(clipboard._read_cmd())
            self.assertIsNone(clipboard._write_cmd())
            with self.assertRaises(clipboard.ClipboardError) as cm:
                clipboard.read_clipboard()
            self.assertIn("PROMPT_CLIPBOARD_WINDOWS", str(cm.exception))
        with mock.patch.object(sys, "platform", "win32"), mock.patch.dict("os.environ", {"PROMPT_CLIPBOARD_WINDOWS": "1"}):
            self.assertEqual(clipboard._read_cmd(), ["powershell", "-NoProfile", "-Command", "Get-Clipboard"])
            self.assertEqual(clipboard._write_cmd(), ["clip"])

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
        with mock.patch.object(clipboard, "_read_cmd", return_value=["pbpaste"]), mock.patch(
            "subprocess.run", return_value=ok_proc
        ):
            self.assertEqual(clipboard.read_clipboard(), "hello")
        with mock.patch.object(clipboard, "_read_cmd", return_value=["pbpaste"]), mock.patch(
            "subprocess.run", return_value=fail_proc
        ):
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


if __name__ == "__main__":
    unittest.main()
