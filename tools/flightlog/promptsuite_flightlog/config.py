"""User-owned configuration, data paths, and diagnostics for PromptSuite Flightlog."""

from __future__ import annotations

import copy
import getpass
import json
import os
import socket
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import boundedlog, envflag

PRESETS: dict[str, dict[str, Any]] = {
    "minimal": {"max_payload_bytes": 0, "capture_diffs": False},
    "standard": {"max_payload_bytes": 16384, "capture_diffs": False},
    "forensic": {"max_payload_bytes": 131072, "capture_diffs": True},
}

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "preset": "standard",
    "fail_closed": False,
    "max_segment_bytes": 10 * 1024 * 1024,
    "retention_max_mb": 500,
    "retention_max_days": 90,
    "git_checkpoints": True,
    "anchor": {},
    "signing": {"namespace": "promptsuite-flightlog"},
}


def data_dir() -> Path:
    """Return the user data directory for promptsuite-flightlog."""
    override = os.environ.get("PROMPTSUITE_FLIGHTLOG_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "promptsuite-flightlog"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "promptsuite-flightlog"


def config_path() -> Path:
    return data_dir() / "config.json"


def segments_dir() -> Path:
    return data_dir() / "segments"


def checkpoints_path() -> Path:
    return data_dir() / "checkpoints.jsonl"


def pins_path() -> Path:
    return data_dir() / "pins.json"


def index_db_path() -> Path:
    return data_dir() / "index.db"


def state_path() -> Path:
    return data_dir() / "state.json"


def lock_path() -> Path:
    return data_dir() / "ledger.lock"


def salt_path() -> Path:
    return data_dir() / "hash_salt"


def errors_log_path() -> Path:
    return data_dir() / "errors.log"


def ensure_dirs() -> Path:
    """Create the data and segment directories with owner-only permissions (0700 on POSIX)."""
    root = data_dir()
    segs = segments_dir()
    for folder in (root, segs):
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            os.chmod(folder, 0o700)
    return root


def atomic_write_text(path: Path, content: str, *, mode: int = 0o600) -> None:
    """Atomically write UTF-8 text via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".flightlog-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        if sys.platform != "win32":
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _sanitize_int(val: Any, default: int, *, minimum: int = 0) -> int:
    if isinstance(val, int) and not isinstance(val, bool) and val >= minimum:
        return val
    return default


def load_config() -> dict[str, Any]:
    """Load config.json merged over DEFAULT_CONFIG; fall back to defaults if corrupt/missing."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    path = config_path()
    try:
        raw = path.read_text(encoding="utf-8")
        parsed = json.loads(raw) if raw.strip() else {}
    except (OSError, ValueError):
        return cfg
    if not isinstance(parsed, dict):
        return cfg
    cfg["enabled"] = bool(parsed.get("enabled", cfg["enabled"]))
    preset = parsed.get("preset")
    if isinstance(preset, str) and preset in PRESETS:
        cfg["preset"] = preset
    cfg["fail_closed"] = bool(parsed.get("fail_closed", cfg["fail_closed"]))
    cfg["max_segment_bytes"] = _sanitize_int(
        parsed.get("max_segment_bytes"), DEFAULT_CONFIG["max_segment_bytes"], minimum=1024
    )
    cfg["retention_max_mb"] = _sanitize_int(
        parsed.get("retention_max_mb"), DEFAULT_CONFIG["retention_max_mb"], minimum=0
    )
    cfg["retention_max_days"] = _sanitize_int(
        parsed.get("retention_max_days"), DEFAULT_CONFIG["retention_max_days"], minimum=0
    )
    cfg["git_checkpoints"] = bool(parsed.get("git_checkpoints", cfg["git_checkpoints"]))
    anchor = parsed.get("anchor")
    if isinstance(anchor, dict):
        cfg["anchor"] = {
            k: str(v) for k, v in anchor.items() if k in {"file", "git"} and isinstance(v, str) and v.strip()
        }
    signing = parsed.get("signing")
    if isinstance(signing, dict):
        merged_sign = dict(cfg["signing"])
        for k in ("ssh_key", "allowed_signers", "namespace", "identity"):
            v = signing.get(k)
            if isinstance(v, str) and v.strip():
                merged_sign[k] = v.strip()
        cfg["signing"] = merged_sign
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    """Persist config atomically with 0600 permissions."""
    ensure_dirs()
    atomic_write_text(config_path(), json.dumps(cfg, indent=2, sort_keys=True) + "\n", mode=0o600)


def preset_limits(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return payload size and diff capture limits for the configured preset."""
    name = str(cfg.get("preset", "standard"))
    return dict(PRESETS.get(name, PRESETS["standard"]))


def env_bypass() -> bool:
    """True when PROMPTSUITE_FLIGHTLOG disables recording for this process."""
    return envflag.env_state("PROMPTSUITE_FLIGHTLOG") is False


def get_salt() -> bytes:
    """Return per-install 32-byte random salt (0600), creating it atomically if needed."""
    path = salt_path()
    try:
        raw = path.read_text(encoding="utf-8").strip()
        if raw:
            return bytes.fromhex(raw)
    except (OSError, ValueError):
        pass
    ensure_dirs()
    salt = os.urandom(32)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".salt-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(salt.hex() + "\n")
        if sys.platform != "win32":
            os.chmod(tmp, 0o600)
        try:
            os.link(tmp, path)
            return salt
        except FileExistsError:
            raw = path.read_text(encoding="utf-8").strip()
            return bytes.fromhex(raw) if raw else salt
        except OSError:
            os.replace(tmp, path)
            return salt
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def username() -> str:
    """Return OS operator name or PROMPTSUITE_FLIGHTLOG_USER override."""
    override = os.environ.get("PROMPTSUITE_FLIGHTLOG_USER", "").strip()
    if override:
        return override
    try:
        return getpass.getuser() or "unknown"
    except Exception:
        return "unknown"


def hostname() -> str:
    """Return local machine hostname."""
    try:
        return socket.gethostname() or "unknown"
    except OSError:
        return "unknown"


def now_iso() -> str:
    """Return current UTC ISO-8601 timestamp with millisecond precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def log_error(context: str, exc: BaseException | str) -> None:
    """Append a bounded diagnostic line to 0600 errors.log (best effort)."""
    try:
        ensure_dirs()
        msg = f"{now_iso()} [{context}] {exc!r}" if isinstance(exc, BaseException) else f"{now_iso()} [{context}] {exc}"
        boundedlog.append_line(errors_log_path(), msg)
    except OSError:
        pass


def read_recent_errors(limit: int = 3) -> list[str]:
    """Return up to `limit` recent error lines from errors.log."""
    return boundedlog.tail_lines(errors_log_path(), limit)


def unsafe_purge_reason(target: Path) -> str | None:
    """Return a reason string if `target` is unsafe to recursively delete, else None."""
    if target.is_symlink():
        return f"refusing to purge symlink path: {target}"
    resolved = target.resolve()
    if resolved == resolved.parent:
        return f"refusing to purge filesystem root: {resolved}"
    home = Path.home().resolve()
    if resolved == home or home.is_relative_to(resolved):
        return f"refusing to purge home directory or ancestor: {resolved}"
    if resolved == Path(tempfile.gettempdir()).resolve():
        return f"refusing to purge system temp directory: {resolved}"
    return None

