"""Cross-platform behavior: data folder, SQLite URIs, stdio encoding and doctor on Windows."""
import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_telemetry import cli, copilot, db, report


class DataFolderTests(unittest.TestCase):
    def test_env_wins_everywhere(self):
        with mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_HOME": "/x/y"}):
            self.assertEqual(db.home(), "/x/y")

    def test_windows_uses_local_app_data(self):
        env = {k: v for k, v in os.environ.items() if k != "PROMPTSUITE_TELEMETRY_HOME"}
        env["LOCALAPPDATA"] = os.path.join("C:", "Users", "me", "AppData", "Local")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(db, "WINDOWS", True):
            self.assertEqual(db.home(), os.path.join(env["LOCALAPPDATA"], "promptsuite-telemetry"))
            del os.environ["LOCALAPPDATA"]  # falls back to the profile's AppData\Local
            self.assertTrue(db.home().endswith("promptsuite-telemetry"))

    def test_posix_uses_xdg_style_folder(self):
        env = {k: v for k, v in os.environ.items() if k != "PROMPTSUITE_TELEMETRY_HOME"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(db, "WINDOWS", False):
            self.assertEqual(db.home(), os.path.expanduser("~/.local/share/promptsuite-telemetry"))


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
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_HOME": d}):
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
                mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_HOME": d}), \
                mock.patch.object(db, "WINDOWS", True):
            db.connect().close()
            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                report.doctor(db.connect)
        self.assertIn("Windows ACLs keep them private", out.getvalue())
        self.assertNotIn(" mode ", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class DataHomeTests(unittest.TestCase):
    def test_default_home_and_db_names(self):
        env = {k: v for k, v in os.environ.items() if k != "PROMPTSUITE_TELEMETRY_HOME"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(db, "WINDOWS", False), \
                mock.patch("os.path.expanduser", side_effect=lambda p: p.replace("~", "/h", 1)):
            home = os.path.join("/h", ".local", "share", "promptsuite-telemetry")
            self.assertEqual(os.path.normpath(db.home()), os.path.normpath(home))
            self.assertEqual(os.path.normpath(db.db_path()), os.path.normpath(os.path.join(home, "promptsuite-telemetry.db")))

    def test_env_override_wins(self):
        with mock.patch.dict(os.environ, {"PROMPTSUITE_TELEMETRY_HOME": "/x"}):
            self.assertEqual(db.home(), "/x")


