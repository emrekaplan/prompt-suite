"""Tests for the 1.1.0 improvements: calendar-day windows, MCP version negotiation, 1-hour cache TTL."""
import sqlite3
import unittest
from datetime import date, datetime, timedelta

import recording_on  # noqa: F401  (recording on for hook tests)

from prompt_telemetry import db, insights, mcp_server


def iso_ago(seconds):
    return db.add_seconds(db.now_iso(), -seconds)


class LocalDayStartTests(unittest.TestCase):
    def local(self, iso):
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()

    def test_one_day_starts_at_local_midnight_today(self):
        start = self.local(db.local_day_start(1))
        self.assertEqual((start.date(), start.hour, start.minute, start.second), (date.today(), 0, 0, 0))

    def test_n_days_include_today(self):
        start = self.local(db.local_day_start(3))
        self.assertEqual((start.date(), start.hour), (date.today() - timedelta(days=2), 0))

    def test_stats_window_matches_daily_groups(self):
        conn = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(conn.close)
        db.init_db(conn)
        since = db.local_day_start(2)
        db.upsert_session(conn, "s", "claude-code")
        for pid, ts in (("in", since), ("out", db.add_seconds(since, -1))):
            conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, cost_basis) "
                         "VALUES (?,?,?,?,'api_list')", (pid, "s", "claude-code", ts))
        mcp_server._last_sync = float("inf")  # skip the Copilot import
        self.addCleanup(setattr, mcp_server, "_last_sync", 0.0)
        rows = mcp_server.call_tool(conn, "daily_spend", {"days": 2})
        self.assertEqual(sum(r["prompts"] for r in rows), 1)
        self.assertEqual(len(rows), 1)  # exactly one whole local day, no partial oldest day


class ProtocolNegotiationTests(unittest.TestCase):
    def init(self, params):
        request = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
        if params is not None:
            request["params"] = params
        return mcp_server.handle(request, None)["result"]["protocolVersion"]

    def test_supported_version_is_echoed(self):
        for v in mcp_server.SUPPORTED_PROTOCOL_VERSIONS:
            with self.subTest(v=v):
                self.assertEqual(self.init({"protocolVersion": v}), v)

    def test_unknown_or_missing_version_gets_latest(self):
        for params in ({"protocolVersion": "1999-01-01"}, {}, None, {"protocolVersion": 5}):
            with self.subTest(params=params):
                self.assertEqual(self.init(params), mcp_server.SUPPORTED_PROTOCOL_VERSIONS[0])


class HourCacheTtlTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(self.conn.close)
        db.init_db(self.conn)

    def rebuild_after_gap(self, session, cw1h):
        db.upsert_session(self.conn, session, "claude-code")
        pid = f"p-{session}"
        self.conn.execute("INSERT INTO prompts (prompt_id, session_id, client, started_at, cost_basis) "
                          "VALUES (?,?,?,?,'api_list')", (pid, session, "claude-code", iso_ago(3000)))
        for key, ts in (("a", iso_ago(3000)), ("b", iso_ago(2000))):  # 1000 s apart: > 5 min, < 1 h
            db.upsert_call(self.conn, {"call_key": f"{session}{key}", "prompt_id": pid, "client": "claude-code",
                                       "model": "claude-opus-5", "ts": ts, "cache_write_tokens": 60_000,
                                       "cache_write_1h_tokens": cw1h})
        db.recompute_prompt(self.conn, pid)
        return pid

    def test_gap_under_an_hour_is_live_for_one_hour_cache_sessions(self):
        five = self.rebuild_after_gap("five", 0)
        hour = self.rebuild_after_gap("hour", 60_000)
        found = {f["prompt_id"]: f for f in insights.find_waste(self.conn, days=1)["findings"]}
        self.assertEqual((found[five]["rebuilds_after_idle"], found[five]["rebuilds_while_cache_live"]), (1, 0))
        self.assertEqual((found[hour]["rebuilds_after_idle"], found[hour]["rebuilds_while_cache_live"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
