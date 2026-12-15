import os
import unittest
from unittest import mock

from promptsuite_shield import config


class EnvBypassParityTests(unittest.TestCase):
    """Every tool must read the same falsy/truthy spellings (see tools/_shared/envflag.py)."""

    def test_falsy_spellings_disable(self) -> None:
        for raw in ("0", "false", "OFF", " No "):
            with mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD": raw}):
                self.assertTrue(config.env_bypass(), raw)

    def test_other_values_do_not_disable(self) -> None:
        for raw in ("", "1", "true", "maybe"):
            with mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD": raw}):
                self.assertFalse(config.env_bypass(), raw)


if __name__ == "__main__":
    unittest.main()
