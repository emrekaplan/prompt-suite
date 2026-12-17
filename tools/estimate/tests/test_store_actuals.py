"""Tests for the SQLite store, calibration, and actual-usage readers."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from unittest import mock

from helpers import IsolatedCase

from promptsuite_estimate import actuals, config, store


def pending(conn: sqlite3.Connection, session: str = "s1", **over: object) -> sqlite3.Row:
    fields: dict[str, object] = dict(
        session_hash=session, prompt_hash="p", host="claude", repo="r", task="edit", effort="medium",
        pred_fresh=100, pred_cached=1000, pred_out_low=500, pred_out_mid=1000, pred_out_high=2000,
        pred_turn=2100, warned=0,
    )
    fields.update(over)
    store.record_pending(conn, **fields)
    row = store.pending_for(conn, str(fields["session_hash"]))
    assert row is not None
    return row


class StoreTests(IsolatedCase):
    def test_connect_permissions_and_hashes(self) -> None:
        conn = store.connect()
        conn.close()
        if sys.platform != "win32":
            self.assertEqual(config.db_path().stat().st_mode & 0o777, 0o600)
        a, b = store.keyed_hash("session", "x"), store.keyed_hash("prompt", "x")
        self.assertNotEqual(a, b)
        self.assertEqual(a, store.keyed_hash("session", "x"))
        self.assertEqual(len(a), 64)
        with mock.patch.object(store, "hash_salt", return_value=b""):
            self.assertEqual(len(store.keyed_hash("session", "x")), 64)
        # bad salt file is regenerated; unwritable data dir degrades to no salt
        config.salt_path().write_text("zz", encoding="utf-8")
        self.assertEqual(len(store.hash_salt()), 32)
        config.salt_path().unlink()
        with mock.patch.object(config, "ensure_data_dir", side_effect=OSError("ro")):
            self.assertEqual(store.hash_salt(), b"")

    def test_errors_log(self) -> None:
        self.assertEqual(store.read_recent_errors(), [])
        store.log_error("here", ValueError("bad"))
        store.log_error("there", KeyError("k"))
        self.assertEqual(len(store.read_recent_errors(1)), 1)
        self.assertIn("ValueError: bad", store.read_recent_errors()[0])
        with mock.patch.object(config, "ensure_data_dir", side_effect=OSError("ro")):
            store.log_error("x", ValueError("never raises"))

    def test_errors_log_is_bounded(self) -> None:
        config.ensure_data_dir()
        config.errors_log_path().write_text("old line\n" * 20000, encoding="utf-8")  # 180 KB legacy log
        store.log_error("here", ValueError("fresh"))
        self.assertLessEqual(config.errors_log_path().stat().st_size, 64 * 1024)
        self.assertIn("ValueError: fresh", store.read_recent_errors(1)[0])

    def test_complete_calibrate_and_accuracy(self) -> None:
        conn = store.connect()
        self.assertEqual(store.calibration_for(conn, "claude", "r")["scope"], "default")
        for i in range(4):
            row = pending(conn, f"s{i}", repo="r" if i < 3 else "other", host="claude" if i < 3 else "copilot")
            err = store.complete(conn, row, fresh=150, cached=900, out=800)
            self.assertEqual(err, round(100 * (950 - 1100) / 1100, 1))
        failed = pending(conn, "sf", pred_fresh=0, pred_out_mid=0)
        store.complete(conn, failed, fresh=10, cached=0, out=10, status="failed")
        store.recalibrate(conn)
        cal = store.calibration_for(conn, "claude", "r")
        self.assertEqual(cal["scope"], "repo:r")
        self.assertGreater(cal["token_factor"], 1.0)
        self.assertLess(cal["out_p50"], 1.0)
        self.assertEqual(store.calibration_for(conn, "claude", "none")["scope"], "host:claude")
        self.assertEqual(store.calibration_for(conn, "x", "y")["scope"], "global")
        scopes = {r["scope"] for r in store.calibration_rows(conn)}
        self.assertIn("host:copilot", scopes)
        self.assertEqual(store.accuracy(conn, 30, None)[0]["n"], 4)
        by_repo = {r["group"]: r for r in store.accuracy(conn, 30, "repo")}
        self.assertEqual(set(by_repo), {"r", "other"})
        self.assertEqual(by_repo["r"]["output_in_range_pct"], 100.0)
        self.assertEqual(len(store.accuracy(conn, 30, "task")), 1)
        self.assertEqual(store.reset_calibration(conn) > 0, True)
        self.assertEqual(store.calibration_rows(conn), [])
        conn.close()

    def test_empty_ratio_branches(self) -> None:
        conn = store.connect()
        row = pending(conn, pred_fresh=0, pred_out_mid=0)
        store.complete(conn, row, fresh=5, cached=0, out=5)
        store.recalibrate(conn)
        cal = store.calibration_rows(conn)[0]
        self.assertEqual(cal["token_factor"], 1.0)
        self.assertEqual(cal["out_p50"], 1.0)
        conn.close()

    def test_stats_tail_prune_latest_mark(self) -> None:
        conn = store.connect()
        self.assertIsNone(store.latest(conn, None))
        r1 = pending(conn, "a", warned=1)
        r2 = pending(conn, "b")
        store.mark(conn, r2, "uncalibrated")
        s = store.stats(conn)
        self.assertEqual((s["total"], s["pending"], s["uncalibrated"], s["warned"]), (2, 1, 1, 1))
        self.assertEqual(len(store.tail(conn, 1)), 1)
        self.assertEqual(store.latest(conn, "a")["id"], r1["id"])
        self.assertEqual(store.latest(conn, "unknown")["id"], r2["id"])
        self.assertEqual(store.prune(conn, 0), 0)
        conn.execute("UPDATE estimates SET ts='2000-01-01T00:00:00Z'")
        self.assertEqual(store.prune(conn, 1), 2)
        conn.close()

    def test_otel_offsets(self) -> None:
        conn = store.connect()
        self.assertEqual(store.get_offset(conn, "p"), (0, 0))
        store.set_offset(conn, "p", 5, 9)
        self.assertEqual(store.get_offset(conn, "p"), (5, 9))
        conn.close()


def assistant(uid: str, **usage: int) -> str:
    return json.dumps({"type": "assistant", "message": {"id": uid, "usage": usage}})


class ActualsTests(IsolatedCase):
    def transcript(self, lines: list[str]) -> str:
        path = self.root / "t.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(path)

    def test_session_fill(self) -> None:
        self.assertIsNone(actuals.session_fill(None))
        self.assertIsNone(actuals.session_fill(str(self.root / "missing.jsonl")))
        path = self.transcript(
            [
                "garbage",
                "[1]",
                assistant("m1", input_tokens=10, cache_read_input_tokens=100, output_tokens=5),
                json.dumps({"type": "assistant", "isSidechain": True, "message": {"usage": {"input_tokens": 9999}}}),
                json.dumps({"type": "assistant", "message": {"usage": "bad"}}),
                json.dumps({"type": "assistant", "message": "bad"}),
                assistant("m2", input_tokens=20, cache_creation_input_tokens=30, cache_read_input_tokens=200, output_tokens="x"),
            ]
        )
        self.assertEqual(actuals.session_fill(path), 250)
        self.assertIsNone(actuals.session_fill(self.transcript(["{}"])))

    def test_turn_actuals(self) -> None:
        self.assertIsNone(actuals.turn_actuals(None))
        user = json.dumps({"type": "user", "message": {"content": "do it"}})
        user_blocks = json.dumps({"type": "user", "message": {"content": [{"type": "text", "text": "x"}]}})
        tool_result = json.dumps({"type": "user", "message": {"content": [{"type": "tool_result"}]}})
        sidechain = json.dumps({"type": "user", "isSidechain": True, "message": {"content": "sub"}})
        no_content = json.dumps({"type": "user", "message": {}})
        path = self.transcript(
            [
                assistant("old", input_tokens=999, output_tokens=999),
                user,
                assistant("a", input_tokens=5, cache_creation_input_tokens=100, cache_read_input_tokens=1000, output_tokens=40),
                assistant("a", input_tokens=5, cache_creation_input_tokens=100, cache_read_input_tokens=1000, output_tokens=50),
                tool_result,
                sidechain,
                no_content,
                json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 2, "output_tokens": 7}}}),
            ]
        )
        self.assertEqual(actuals.turn_actuals(path), {"fresh": 107, "cached": 1000, "out": 57})
        path2 = self.transcript([assistant("z", input_tokens=1, output_tokens=2), user_blocks])
        self.assertIsNone(actuals.turn_actuals(path2))
        self.assertIsNone(actuals.turn_actuals(self.transcript([user])))

    def test_read_otel_offsets_and_rotation(self) -> None:
        conn = store.connect()
        self.assertIsNone(actuals.read_otel(conn, None))
        self.assertIsNone(actuals.read_otel(conn, str(self.root / "missing.jsonl")))
        path = self.root / "otel.jsonl"
        span = {"attributes": {"gen_ai.usage.input_tokens": 100, "gen_ai.usage.output_tokens": 20}}
        nested = {"span": {"attributes": {"gen_ai.usage.input_tokens": 5, "gen_ai.usage.output_tokens": "x"}}}
        path.write_text(
            json.dumps(span) + "\nnot json\n" + json.dumps(nested) + "\n[1]\n" + json.dumps({"x": 1}) + '\n{"partial":',
            encoding="utf-8",
        )
        self.assertEqual(actuals.read_otel(conn, str(path)), {"fresh": 105, "cached": 0, "out": 20})
        self.assertIsNone(actuals.read_otel(conn, str(path)))  # offset advanced, partial line retried later
        with open(path, "a", encoding="utf-8") as f:
            f.write(' 1}\n' + json.dumps(span) + "\n")
        self.assertEqual(actuals.read_otel(conn, str(path)), {"fresh": 100, "cached": 0, "out": 20})
        size_before = path.stat().st_size
        path.write_text(json.dumps(span) + "\n", encoding="utf-8")  # rotated/truncated by the exporter
        self.assertLess(path.stat().st_size, size_before)
        self.assertEqual(actuals.read_otel(conn, str(path)), {"fresh": 100, "cached": 0, "out": 20})
        self.assertTrue(path.exists())
        conn.close()
        os.environ.pop("COPILOT_OTEL_FILE_EXPORTER_PATH", None)
        self.assertEqual(Path(path).read_text(encoding="utf-8").count("\n"), 1)

    def test_log_error_redacts_oserror_filename_and_truncates(self) -> None:
        import errno

        secret_prompt_path = "/tmp/SECRET_PROMPT_LEAK_TOKEN_999"
        store.log_error("hook", OSError(errno.ENAMETOOLONG, "File name too long", secret_prompt_path))
        store.log_error("hook2", OSError(None, "plain os error", "/SECRET_PATH_2"))
        store.log_error("hook3", ValueError(("X" * 200) + "\nSECOND_LINE_SECRET"))
        store.log_error("hook4", ValueError(""))
        text = config.errors_log_path().read_text(encoding="utf-8")
        self.assertNotIn("SECRET_PROMPT_LEAK_TOKEN_999", text)
        self.assertNotIn("SECRET_PATH_2", text)
        self.assertNotIn("SECOND_LINE_SECRET", text)
        self.assertIn(f"[Errno {errno.ENAMETOOLONG}] File name too long", text)
        self.assertIn("plain os error", text)
        self.assertIn("X" * 120, text)
        self.assertNotIn("X" * 121, text)

    def test_hash_salt_creation_and_concurrency(self) -> None:
        import stat
        from concurrent.futures import ThreadPoolExecutor
        from unittest import mock

        from promptsuite_estimate import config as est_config

        # Empty and corrupt salt files regenerate cleanly
        salt_file = est_config.salt_path()
        est_config.ensure_data_dir()
        salt_file.write_text("", encoding="utf-8")
        self.assertEqual(len(store.hash_salt()), 32)
        salt_file.write_text("not-hex!", encoding="utf-8")
        self.assertEqual(len(store.hash_salt()), 32)

        # Concurrent salt creation converges on identical 32-byte 0o600 salt
        salt_file.unlink()
        with ThreadPoolExecutor(max_workers=4) as pool:
            salts = list(pool.map(lambda _: store.hash_salt(), range(8)))
        self.assertEqual(len(set(salts)), 1)
        self.assertEqual(len(salts[0]), 32)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(salt_file.stat().st_mode), 0o600)

        # FileExistsError fallback on os.link reads peer-created salt without temp leftovers
        salt_file.unlink()

        def race_link(src, dst):
            with open(dst, "w", encoding="utf-8") as f:
                f.write(("cd" * 32) + "\n")
            raise FileExistsError("peer won")

        with mock.patch("promptsuite_estimate.store.os.link", side_effect=race_link):
            self.assertEqual(store.hash_salt(), b"\xcd" * 32)
        self.assertEqual(list(salt_file.parent.glob(".salt-*")), [])
