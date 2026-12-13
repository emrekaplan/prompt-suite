"""Cross-platform behavior: data folder, SQLite URIs, stdio encoding and doctor on Windows."""
import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prompt_telemetry import cli, copilot, db, report


class DataFolderTests(unittest.TestCase):
    def test_env_wins_everywhere(self):
        with mock.patch.dict(os.environ, {"PROMPT_TELEMETRY_HOME": "/x/y"}):
            self.assertEqual(db.home(), "/x/y")

    def test_windows_uses_local_app_data(self):
        env = {k: v for k, v in os.environ.items() if k != "PROMPT_TELEMETRY_HOME"}
        env["LOCALAPPDATA"] = os.path.join("C:", "Users", "me", "AppData", "Local")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(db, "WINDOWS", True):
            self.assertEqual(db.home(), os.path.join(env["LOCALAPPDATA"], "prompt-telemetry"))
            del os.environ["LOCALAPPDATA"]  # falls back to the profile's AppData\Local
            self.assertTrue(db.home().endswith("prompt-telemetry"))

    def test_posix_uses_xdg_style_folder(self):
        env = {k: v for k, v in os.environ.items() if k != "PROMPT_TELEMETRY_HOME"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(db, "WINDOWS", False):
            self.assertEqual(db.home(), os.path.expanduser("~/.local/share/prompt-telemetry"))


class SqliteUriTests(unittest.TestCase):
    def test_uri_opens_read_only_even_with_spaces_and_relative_paths(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "with space" / "t.db"
            path.parent.mkdir()
            sqlite3.connect(path).close()
            uri = db.sqlite_uri(str(path))
            self.assertTrue(uri.startswith("file:") and uri.endswith("?mode=ro"))
            conn = sqlite3.connect(uri, uri=True)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute("CREATE TABLE t (x)")
            finally:
                conn.close()
            cwd = os.getcwd()
            try:
                os.chdir(path.parent)
                self.assertEqual(db.sqlite_uri("t.db"), db.sqlite_uri(os.path.join(os.getcwd(), "t.db")))
            finally:
                os.chdir(cwd)


class OtelFilesTests(unittest.TestCase):
    def test_same_file_spelled_two_ways_is_listed_once(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"PROMPT_TELEMETRY_HOME": d}):
            db.ensure_dirs()
            f = os.path.join(db.otel_dir(), "copilot-cli.jsonl")
            Path(f).write_text("{}\n")
            other = db.otel_dir() + os.sep + "." + os.sep + "copilot-cli.jsonl"  # like `otel/` + name on Windows
            with mock.patch.dict(os.environ, {"COPILOT_OTEL_FILE_EXPORTER_PATH": other}):
                self.assertEqual(copilot.default_files(), [other])


class StdioTests(unittest.TestCase):
    def test_utf8_stdio_reconfigures_non_utf8_streams(self):
        streams = [io.TextIOWrapper(io.BytesIO(), encoding="cp1252") for _ in range(3)]
        utf8 = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.multiple("sys", stdin=streams[0], stdout=streams[1], stderr=utf8):
            cli.utf8_stdio()
        self.assertEqual([s.encoding for s in streams[:2]], ["utf-8", "utf-8"])
        streams[1].write("⚠ ↳ ·")  # characters cp1252 cannot encode
        self.assertEqual(utf8.encoding, "utf-8")


class DoctorWindowsTests(unittest.TestCase):
    def test_doctor_reports_acls_instead_of_modes(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"PROMPT_TELEMETRY_HOME": d}), \
                mock.patch.object(db, "WINDOWS", True):
            db.connect().close()
            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                report.doctor(db.connect)
        self.assertIn("Windows ACLs keep them private", out.getvalue())
        self.assertNotIn(" mode ", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class MigrationTests(unittest.TestCase):
    def _run(self, make_old, make_new=False, fail_rename=False):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            env = {k: v for k, v in os.environ.items() if k != "PROMPT_TELEMETRY_HOME"}
            env["HOME"] = env["USERPROFILE"] = d
            old = os.path.join(d, ".local", "share", "prompt_telemetry")
            new = os.path.join(d, ".local", "share", "prompt-telemetry")
            norm = os.path.normpath
            expand = lambda p: norm(p.replace("~", d, 1))  # noqa: E731 - same on every OS
            if make_old:
                os.makedirs(old)
                open(os.path.join(old, "prompt_telemetry.db"), "w").write("x")
            if make_new:
                os.makedirs(new)
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(db, "WINDOWS", False), \
                    mock.patch("os.path.expanduser", side_effect=expand):
                if fail_rename:
                    with mock.patch("os.rename", side_effect=PermissionError):
                        return norm(db.home()) == old, db.db_path().endswith("prompt_telemetry.db"), os.path.isdir(old)
                return norm(db.home()) == new, db.db_path().endswith("prompt_telemetry.db"), os.path.isdir(old)

    def test_legacy_folder_is_renamed_once_and_db_kept(self):
        self.assertEqual(self._run(True), (True, True, False))

    def test_rename_failure_keeps_using_legacy_folder(self):
        self.assertEqual(self._run(True, fail_rename=True), (True, True, True))

    def test_new_folder_wins_and_legacy_is_left_alone(self):
        self.assertEqual(self._run(True, make_new=True), (True, False, True))

    def test_fresh_install_uses_new_names(self):
        self.assertEqual(self._run(False), (True, False, False))
