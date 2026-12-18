"""User settings in config.json: recording on/off, storage backend and automatic summaries.

Stdlib only and no SQLite, so hooks can check them cheaply before doing any work.
"""
from __future__ import annotations

import json
import os

from . import db
from .envflag import env_state

_STORES = ("sqlite", "jsonl")
SUMMARY_FORMATS = ("md", "json")
DEFAULT_ENABLED = False  # new installs record nothing until `python -m promptsuite_telemetry on`
EPOCH = "1970-01-01T00:00:00Z"


def env_bypass() -> bool:
    """Return True when PROMPTSUITE_TELEMETRY explicitly disables hook capture for this process."""
    return env_state("PROMPTSUITE_TELEMETRY") is False


def config_path() -> str:
    return os.path.join(db.home(), "config.json")


def load() -> dict:
    try:
        with open(config_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data: dict):
    """Atomic, owner-only write that keeps keys this module does not know about."""
    db.ensure_dirs()
    path = config_path()
    tmp = f"{path}.tmp-{os.getpid()}"
    fd = db.private_open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


# ---- recording on / off -------------------------------------------------

def _has_data() -> bool:
    """True for an install from before 1.8.0 (a database or prompts.jsonl already exists)."""
    return os.path.exists(db.db_path()) or os.path.exists(os.path.join(db.home(), "prompts.jsonl"))


def enabled(cfg: dict | None = None) -> bool:
    """config.json `enabled`; when unset, DEFAULT_ENABLED, except that an existing install keeps
    recording (before 1.8.0 recording was on by default and the key was only written by on/off)."""
    value = (load() if cfg is None else cfg).get("enabled")
    if isinstance(value, bool):
        return value
    return DEFAULT_ENABLED or _has_data()


def mark_new_install() -> bool:
    """Called by `init` before it creates any data: write the default state explicitly, so the
    database init creates does not make the install look like an old one. Returns the state."""
    cfg = load()
    if isinstance(cfg.get("enabled"), bool) or _has_data():
        return enabled(cfg)
    cfg["enabled"] = DEFAULT_ENABLED
    if not DEFAULT_ENABLED:
        cfg["off_periods"] = [[EPOCH, None]]
    save(cfg)
    return DEFAULT_ENABLED


def set_enabled(on: bool) -> bool:
    """Turn recording on or off. Returns False if it already was in that state.

    Off periods are kept so data written while off (Claude transcripts, Copilot OTel files) is
    skipped when those files are read again after recording is turned back on."""
    cfg = load()
    if enabled(cfg) == on:
        return False
    periods = [p for p in cfg.get("off_periods", []) if isinstance(p, list) and len(p) == 2]
    now = db.now_iso()
    if on:
        if periods and periods[-1][1] is None:
            periods[-1][1] = now
        else:  # off by default, never turned on: skip everything written before now
            periods.append([EPOCH, now])
    else:
        periods.append([now, None])
    cfg["enabled"] = on
    cfg["off_periods"] = periods
    save(cfg)
    return True


def off_periods(cfg: dict | None = None) -> list:
    cfg = load() if cfg is None else cfg
    return [p for p in cfg.get("off_periods", []) if isinstance(p, list) and len(p) == 2]


def recording_at(ts: str | None, periods: list | None = None) -> bool:
    """False if `ts` (UTC ISO) falls inside a period when recording was off."""
    if not ts:
        return True
    for start, end in (off_periods() if periods is None else periods):
        if isinstance(start, str) and ts >= start and (end is None or ts < end):
            return False
    return True


# ---- storage backend ----------------------------------------------------

def sqlite_available() -> bool:
    return db.sqlite3 is not None


def store() -> str:
    """'sqlite' normally; 'jsonl' when this Python has no sqlite3 module or the user asked for it
    with PROMPTSUITE_TELEMETRY_STORE=jsonl."""
    want = os.environ.get("PROMPTSUITE_TELEMETRY_STORE", "").strip().lower()
    if want == "jsonl" or not sqlite_available():
        return "jsonl"
    return "sqlite"


# ---- automatic summary --------------------------------------------------

def summary_formats(cfg: dict | None = None) -> list:
    value = (load() if cfg is None else cfg).get("summary", [])
    value = [value] if isinstance(value, str) else value
    return [f for f in value if f in SUMMARY_FORMATS] if isinstance(value, list) else []


def set_summary_formats(formats: list):
    cfg = load()
    cfg["summary"] = [f for f in SUMMARY_FORMATS if f in formats]
    save(cfg)
