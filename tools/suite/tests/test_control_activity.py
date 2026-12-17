"""Tests for in-flight and recent-activity collectors."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from _helpers import env_for

from promptsuite.control import activity


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TestActivity(unittest.TestCase):
    def test_empty_stores(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, env_for(Path(td)), clear=False):
            out = activity.collect_activity()
            self.assertEqual(out["in_flight"], [])
            self.assertEqual(out["feed"], [])

    def test_collects_numbers_only(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = env_for(root)
            for key in ("tel", "est", "cmp", "shield"):
                (root / key).mkdir()
            now = _now_iso()

            tel = sqlite3.connect(root / "tel" / "promptsuite-telemetry.db")
            tel.execute(
                "CREATE TABLE prompts (prompt_id TEXT, client TEXT, model TEXT, started_at TEXT, status TEXT,"
                " tool_call_count INT, input_tokens INT, output_tokens INT, prompt_preview TEXT)"
            )
            tel.execute("INSERT INTO prompts VALUES ('abcdef123456','claude','opus',?,'open',2,10,5,'SECRET TEXT')", (now,))
            tel.execute("INSERT INTO prompts VALUES ('zzzzzzzz9999','copilot',NULL,?,'ok',0,1,1,'x')", (now,))
            tel.commit()
            tel.close()

            est = sqlite3.connect(root / "est" / "promptsuite-estimate.db")
            est.execute(
                "CREATE TABLE estimates (id INTEGER PRIMARY KEY, ts TEXT, host TEXT, task TEXT, pred_turn INT,"
                " warned INT, status TEXT)"
            )
            est.execute("INSERT INTO estimates VALUES (1, ?, 'claude', 'edit', 1200, 1, 'pending')", (now,))
            est.commit()
            est.close()

            cmp_ = sqlite3.connect(root / "cmp" / "promptsuite-compact.db")
            cmp_.execute("CREATE TABLE events (ts REAL, surface TEXT, command TEXT, tokens_in INT, tokens_out INT)")
            cmp_.execute("INSERT INTO events VALUES (?, 'bash', 'secret-cmd', 100, 40)", (time.time(),))
            cmp_.commit()
            cmp_.close()

            events = root / "shield" / "events.jsonl"
            events.write_text(
                "\n".join(
                    [
                        "not json",
                        json.dumps({"ts": "2000-01-01T00:00:00Z", "action": "block"}),
                        json.dumps({"ts": now, "action": "block", "category": "secret", "rule_id": "aws-key"}),
                        json.dumps(["not", "a", "dict"]),
                    ]
                ),
                encoding="utf-8",
            )

            with mock.patch.dict(os.environ, env, clear=False):
                out = activity.collect_activity()
            blob = json.dumps(out)
            self.assertNotIn("SECRET TEXT", blob)
            self.assertNotIn("secret-cmd", blob)
            tools = {e["tool"] for e in out["feed"]}
            self.assertEqual(tools, {"telemetry", "estimate", "compact", "shield"})
            self.assertEqual({e["tool"] for e in out["in_flight"]}, {"telemetry", "estimate"})
            self.assertEqual(out["in_flight"][0]["tool"] in ("telemetry", "estimate"), True)
            self.assertEqual(
                [e for e in out["in_flight"] if e["tool"] == "telemetry"][0]["id"], "abcdef12"
            )

    def test_broken_stores_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for key in ("tel", "est", "cmp", "shield"):
                (root / key).mkdir()
            for rel in ("tel/promptsuite-telemetry.db", "est/promptsuite-estimate.db", "cmp/promptsuite-compact.db"):
                sqlite3.connect(root / rel).close()  # empty DB, missing tables
            (root / "shield" / "events.jsonl").mkdir()  # unreadable as a file
            with mock.patch.dict(os.environ, env_for(root), clear=False):
                out = activity.collect_activity()
            self.assertEqual(out["feed"], [])
            self.assertEqual(out["in_flight"], [])

    def test_shield_feed_seeks_tail_on_large_events_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for key in ("tel", "est", "cmp", "shield"):
                (root / key).mkdir()
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            old_line = json.dumps({"ts": "2000-01-01T00:00:00Z", "action": "block", "rule_id": "old"}) + "\n"
            repeat = (160 * 1024) // len(old_line) + 1
            tail_line = json.dumps({"ts": now, "action": "block", "category": "secret", "rule_id": "tail-hit"}) + "\n"
            (root / "shield" / "events.jsonl").write_text(old_line * repeat + tail_line, encoding="utf-8")
            with mock.patch.dict(os.environ, env_for(root), clear=False):
                out = activity.collect_activity()
            shield_events = [e for e in out["feed"] if e["tool"] == "shield"]
            self.assertEqual(len(shield_events), 1)
            self.assertIn("tail-hit", shield_events[0]["detail"])


if __name__ == "__main__":
    unittest.main()
