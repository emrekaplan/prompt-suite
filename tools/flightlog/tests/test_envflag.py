"""Tests for the vendored envflag helper."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from promptsuite_flightlog import config, envflag


class EnvFlagTests(unittest.TestCase):
    def test_falsy_and_truthy_spellings(self) -> None:
        for raw in ("0", "false", "OFF", " No "):
            with mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG": raw}):
                self.assertFalse(envflag.env_state("PROMPTSUITE_FLIGHTLOG"))
                self.assertTrue(config.env_bypass())
        for raw in ("1", "true", "ON", " Yes "):
            with mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG": raw}):
                self.assertTrue(envflag.env_state("PROMPTSUITE_FLIGHTLOG"))
                self.assertFalse(config.env_bypass())
        for raw in ("", "maybe"):
            with mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG": raw}):
                self.assertIsNone(envflag.env_state("PROMPTSUITE_FLIGHTLOG"))
                self.assertFalse(config.env_bypass())
