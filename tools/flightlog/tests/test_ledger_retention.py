"""Tests for ledger hash chaining, segment rotation, pins, ring-buffer pruning, and SQLite index."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from promptsuite_flightlog import config, ledger


class LedgerRetentionTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "fl-home"
        patcher = mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG_HOME": str(self.home)}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _cfg(self, **overrides: int) -> dict:
        cfg = config.load_config()
        cfg["enabled"] = True
        cfg.update(overrides)
        config.save_config(cfg)
        return cfg

    def test_append_verify_and_tamper_detection(self) -> None:
        cfg = self._cfg()
        e1 = ledger.append_event(
            flight_id="f1",
            client="claude-code",
            kind="user_prompt",
            actor="user",
            meta={"repo": "demo", "branch": "main"},
            payload={"prompt": "fix bug"},
            cfg=cfg,
        )
        with mock.patch(
            "promptsuite_flightlog.ledger.uuid.uuid4",
            return_value=mock.Mock(hex="1234567890abcdef0123456789abcdef"),
        ):
            e2 = ledger.append_event(
                flight_id="f1",
                client="claude-code",
                kind="tool_post",
                actor="tool",
                meta={"repo": "demo", "branch": "main", "tool_name": "Edit"},
                payload={"tool_name": "Edit", "file_path": "a.py", "before_sha256": "aaa", "after_sha256": "bbb", "status": "ok"},
                cfg=cfg,
            )
        self.assertEqual((e1["seq"], e2["seq"]), (1, 2))
        ver = ledger.verify_ledger()
        self.assertTrue(ver["ok"], ver)
        self.assertEqual(ver["events"], 2)

        # Queries and auto-reindex after index corruption
        self.assertEqual(len(ledger.list_flights(days=7, repo="demo")), 1)
        self.assertEqual(ledger.resolve_flight_id("last"), "f1")
        self.assertEqual(ledger.resolve_flight_id("f"), "f1")
        self.assertIsNone(ledger.resolve_flight_id("missing"))
        self.assertEqual(len(ledger.flight_timeline("f1", kind="tool_post")), 1)
        self.assertEqual(ledger.get_event("1")["seq"], 1)
        self.assertEqual(ledger.get_event("last")["seq"], 2)
        self.assertEqual(ledger.get_event("123456")["seq"], 2)
        self.assertEqual(ledger.get_event("1234567890ab")["seq"], 2)
        self.assertIsNone(ledger.get_event("999999"))
        self.assertEqual(len(ledger.search_events("fix", flight_id="f1", days=7)), 1)
        self.assertEqual(len(ledger.query_files(flight_id="f1", path_substr="a.py", days=7)), 1)
        self.assertEqual(ledger.stats_summary(days=7)["flights"], 1)

        config.index_db_path().write_bytes(b"corrupt sqlite bytes" * 10)
        # Appending still succeeds even with corrupt index.db!
        e3 = ledger.append_event(
            flight_id="f1",
            client="claude-code",
            kind="session_end",
            actor="system",
            payload={"status": "closed"},
            cfg=cfg,
        )
        self.assertEqual(e3["seq"], 3)
        # Read query auto-recovers via reindex()
        self.assertEqual(len(ledger.flight_timeline("f1")), 3)

        # Tamper payload -> verify catches payload_hash mismatch
        seg = ledger.list_segments()[0]
        orig = seg.read_text(encoding="utf-8")
        lines = orig.splitlines()
        rec = json.loads(lines[0])
        rec["payload"]["prompt"] = "tampered!"
        lines[0] = ledger.canonical_json(rec)
        seg.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertIn("payload_hash mismatch", ledger.verify_ledger()["problems"][0])

        # Tamper header -> event_hash mismatch
        seg.write_text(orig, encoding="utf-8")
        lines = orig.splitlines()
        rec = json.loads(lines[0])
        rec["actor"] = "attacker"
        lines[0] = ledger.canonical_json(rec)
        seg.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertIn("event_hash mismatch", ledger.verify_ledger()["problems"][0])

        # Delete line 1 -> seq gap without checkpoint
        lines = orig.splitlines()[1:]
        seg.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertIn("seq gap", ledger.verify_ledger()["problems"][0])

    def test_rotation_pins_checkpoints_and_strict_verify(self) -> None:
        cfg = self._cfg(max_segment_bytes=1200, retention_max_mb=0, retention_max_days=0)
        old_ts = (datetime.now(timezone.utc) - timedelta(days=120)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for i in range(6):
            ledger.append_event(
                flight_id=f"flight-{i}",
                client="claude-code",
                kind="user_prompt",
                actor="user",
                meta={"tags": [f"t{i}"]},
                payload={"prompt": f"payload-{i} " + ("x" * 200)},
                ts=old_ts if i < 4 else None,
                cfg=cfg,
            )
        segs = ledger.list_segments()
        self.assertGreaterEqual(len(segs), 3)

        # Pin the oldest flight so its segment is protected while newer unpinned segments can still prune
        ledger.pin_flight("flight-0", reason="legal hold", tag="inc-1")
        self.assertEqual(len(ledger.list_flights(pinned_only=True)), 1)

        dry = ledger.prune_segments(max_days=30, dry_run=True)
        self.assertGreaterEqual(dry["skipped_pinned"], 1)
        self.assertTrue(dry["removed_segments"])

        pruned = ledger.prune_segments(max_days=30, dry_run=False)
        self.assertFalse(pruned["dry_run"])
        self.assertTrue(pruned["removed_segments"])
        self.assertIsNotNone(pruned["checkpoint"])

        # Non-strict verify succeeds across bridge checkpoint!
        ver = ledger.verify_ledger()
        self.assertTrue(ver["ok"], ver)
        self.assertGreaterEqual(ver["checkpoints"], 1)

        # Strict verify requires an external anchor covering pruned_through_seq
        strict_fail = ledger.verify_ledger(strict=True)
        self.assertFalse(strict_fail["ok"])
        seq_now, head_now = ledger.ledger_head()
        strict_ok = ledger.verify_ledger(
            anchors=[{"seq": seq_now, "head": head_now, "at": config.now_iso()}],
            strict=True,
        )
        self.assertTrue(strict_ok["ok"], strict_ok)

        # Unpin flight-0
        unp = ledger.unpin_flight("flight-0")
        self.assertTrue(unp["was_pinned"])
        self.assertEqual(len(ledger.list_flights(pinned_only=True)), 0)

    def test_parallel_appends_preserve_strict_sequence(self) -> None:
        cfg = self._cfg()

        def worker(idx: int) -> int:
            rec = ledger.append_event(
                flight_id=f"pf-{idx % 3}",
                client="copilot-cli",
                kind="user_prompt",
                actor="user",
                payload={"prompt": f"hello {idx}"},
                cfg=cfg,
            )
            return int(rec["seq"])

        with ThreadPoolExecutor(max_workers=8) as pool:
            seqs = list(pool.map(worker, range(16)))
        self.assertEqual(sorted(seqs), list(range(1, 17)))
        self.assertTrue(ledger.verify_ledger()["ok"])
