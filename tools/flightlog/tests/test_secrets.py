"""Tests for the vendored secrets detection helper."""

from __future__ import annotations

import unittest

from promptsuite_flightlog import secrets


class SecretsTests(unittest.TestCase):
    def test_luhn_and_detection(self) -> None:
        self.assertTrue(secrets.luhn_valid("4532-0151-1283-0366"))
        self.assertFalse(secrets.luhn_valid("4532-0151-1283-0367"))
        self.assertFalse(secrets.luhn_valid("0000-0000-0000-0000"))
        self.assertFalse(secrets.luhn_valid("12345"))

        aws = "AKIA" + "IOSFODNN7EXAMPLE"
        self.assertTrue(secrets.has_secret_or_pii(f"key={aws}"))
        self.assertTrue(secrets.has_secret_or_pii('api_key = "prod_real_secret_987654"'))
        self.assertTrue(secrets.has_secret_or_pii("card 4532-0151-1283-0366"))
        self.assertFalse(secrets.has_secret_or_pii("hello clean text"))
        self.assertFalse(secrets.has_secret_or_pii('api_key = "[REDACTED:GENERIC:1]"'))
