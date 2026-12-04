"""User settings in config.json: recording on/off, storage backend and automatic summaries.

Stdlib only and no SQLite, so hooks can check them cheaply before doing any work.
"""
import json
import os

from . import db

_STORES = ("sqlite", "jsonl")
SUMMARY_FORMATS = ("md", "json")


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

def enabled(cfg: dict | None = None) -> bool:
    return (load() if cfg is None else cfg).get("enabled", True) is not False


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
    with PROMPT_TELEMETRY_STORE=jsonl."""
    want = os.environ.get("PROMPT_TELEMETRY_STORE", "").strip().lower()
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
