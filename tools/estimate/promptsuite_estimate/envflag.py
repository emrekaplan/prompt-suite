# Vendored from tools/_shared/envflag.py. Edit that file, then run `python tools/_shared/sync.py`.
"""Shared parsing for the PROMPTSUITE_* on/off environment variables."""

from __future__ import annotations

import os

FALSE_VALUES = frozenset({"0", "false", "off", "no"})
TRUE_VALUES = frozenset({"1", "true", "on", "yes"})


def env_state(name: str) -> bool | None:
    """Return False when the variable disables, True when it enables, None when unset or unknown."""
    value = os.environ.get(name, "").strip().lower()
    if value in FALSE_VALUES:
        return False
    if value in TRUE_VALUES:
        return True
    return None
