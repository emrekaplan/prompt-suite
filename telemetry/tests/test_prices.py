"""Shipped prices.csv: official list prices (checked 2026-12-04) and prefix matching."""
import sqlite3
import unittest

import recording_on  # noqa: F401  (recording on for hook tests)

from prompt_telemetry import db, prices


class ShippedPriceTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(self.conn.close)
        db.init_db(self.conn)

    def row(self, model, prompt_tokens=0):
        r = prices.lookup(self.conn, model, "2026-12-04", prompt_tokens)
        self.assertIsNotNone(r, model)
        return r[1], r[4:]  # prefix, (in, out, cw5m, cw1h, cache read)

    def test_list_prices(self):
        expected = {
            "claude-fable-5-2": (8, 40, 10, 16, 0.20),
            "claude-fable-5-1": (10, 50, 12.5, 20, 0.25),
            "claude-fable-5": (10, 50, 12.5, 20, 1),
            "claude-opus-5-5": (4, 20, 5, 8, 0.20),
            "claude-opus-5": (5, 25, 6.25, 10, 0.50),
            "claude-opus-4-8": (5, 25, 6.25, 10, 0.50),
            "claude-opus-4-1-20250805": (15, 75, 18.75, 30, 1.50),
            "claude-sonnet-5-5": (2, 10, 2.5, 4, 0.10),
            "claude-sonnet-5": (2, 10, 2.5, 4, 0.20),
            "claude-sonnet-4.6": (3, 15, 3.75, 6, 0.30),
            "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.20, 0.01),
            "claude-haiku-4-5": (1, 5, 1.25, 2, 0.10),
        }
        for model, want in expected.items():
            with self.subTest(model=model):
                self.assertEqual(self.row(model)[1], want)

    def test_longest_prefix_wins(self):
        self.assertEqual(self.row("claude-opus-4.5")[0], "claude-opus-4-5")
        self.assertEqual(self.row("claude-opus-4-20250514")[0], "claude-opus-4")
        self.assertEqual(self.row("claude-fable-5-1")[0], "claude-fable-5-1")

    def test_haiku_long_prompt_tier_starts_above_100k(self):
        self.assertEqual(self.row("claude-haiku-5-5", 100_000)[1][0], 0.10)
        self.assertEqual(self.row("claude-haiku-5-5", 100_001)[1][0], 0.50)


if __name__ == "__main__":
    unittest.main()
