"""Imported by the test modules: recording is off by default (1.8.0), but most tests exercise the hooks,
so they run with recording on. Tests of the default itself patch `settings.DEFAULT_ENABLED` back to False."""
from promptsuite_telemetry import settings

settings.DEFAULT_ENABLED = True
