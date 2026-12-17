"""Append-only 0600 JSONL event log, keyed HMAC fingerprints, and transient hook state.

Zero raw secrets and zero raw prompts are ever persisted to disk:
- `events.jsonl` stores metadata + keyed HMAC-SHA256 fingerprints only.
- `last-redacted.txt` holds only the redacted prompt text (0600).
- `retry-state.json` stores only a keyed HMAC hash + expiry timestamp (0600).
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import boundedlog, config, filelock

EVENT_GROUP_FIELDS = ("rule", "category", "action", "surface", "repo", "client", "day")


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 seconds precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(ts: str) -> datetime | None:
    if not isinstance(ts, str) or not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def hash_salt() -> bytes:
    """Return per-install 32-byte random salt (0600), creating it atomically if missing."""
    path = config.salt_path()
    corrupt = False
    try:
        raw = path.read_text(encoding="utf-8").strip()
        if raw:
            return bytes.fromhex(raw)
        corrupt = True
    except ValueError:
        corrupt = True
    except OSError:
        pass
    try:
        config.ensure_data_dir()
        salt = os.urandom(32)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".salt-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(salt.hex() + "\n")
            os.chmod(tmp, 0o600)
            if corrupt:
                os.replace(tmp, path)
                return salt
            try:
                os.link(tmp, path)
                return salt
            except FileExistsError:
                raw = path.read_text(encoding="utf-8").strip()
                return bytes.fromhex(raw) if raw else b""
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
    except (OSError, ValueError):
        return b""


def _keyed_hex(payload: str) -> str:
    data = payload.encode("utf-8", "replace")
    salt = hash_salt()
    if salt:
        return hmac.new(salt, data, hashlib.sha256).hexdigest()
    return hashlib.sha256(data).hexdigest()


def fingerprint(rule_id: str, matched_value: str) -> str:
    """Return a 16-hex-char keyed HMAC fingerprint for a finding (never reversible)."""
    return _keyed_hex(f"{rule_id}\0{matched_value}")[:16]


def prompt_hash(text: str) -> str:
    """Return a keyed HMAC-SHA256 digest of a prompt for soft-block retry matching."""
    return _keyed_hex(f"prompt\0{text}")


def _append_line(path: Path, line: str) -> None:
    config.ensure_data_dir()
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    fd = os.open(str(path), flags, 0o600)
    try:
        if sys.platform != "win32":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(line + "\n")
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def _events_lock() -> contextlib.AbstractContextManager[None]:
    """Serialize appends with `prune_events` so a prune cannot drop a concurrent append."""
    config.ensure_data_dir()
    return filelock.locked(config.data_dir() / "events.lock")


def append_event(
    *,
    client: str,
    surface: str,
    action: str,
    rule_id: str,
    category: str,
    severity: str,
    repo: str,
    fp: str,
    ts: str | None = None,
) -> dict[str, Any]:
    """Append a single metadata-only guard event to 0600 events.jsonl."""
    record = {
        "ts": ts or utc_now_iso(),
        "client": client,
        "surface": surface,
        "action": action,
        "rule_id": rule_id,
        "category": category,
        "severity": severity,
        "repo": repo,
        "fingerprint": fp,
    }
    with _events_lock():
        _append_line(config.events_path(), json.dumps(record, separators=(",", ":")))
    return record


def read_events(*, days: int | None = None) -> list[dict[str, Any]]:
    """Read valid event objects from events.jsonl, optionally filtered to the last N days."""
    path = config.events_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(days=days) if days is not None else None
    out: list[dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if cutoff is not None:
            dt = _parse_iso(str(obj.get("ts") or ""))
            if dt is None or dt < cutoff:
                continue
        out.append(obj)
    return out


def tail_events(limit: int = 20) -> list[dict[str, Any]]:
    """Return the most recent `limit` events, newest first."""
    events = read_events()
    return list(reversed(events[-limit:])) if limit > 0 else []


def _group_value(ev: dict[str, Any], group_by: str) -> str:
    if group_by == "rule":
        return str(ev.get("rule_id") or "unknown")
    if group_by == "day":
        ts = str(ev.get("ts") or "")
        return ts[:10] if len(ts) >= 10 else "unknown"
    return str(ev.get(group_by) or "unknown")


def summarize_events(*, days: int = 7, group_by: str = "rule") -> dict[str, Any]:
    """Aggregate event counts over the last `days` grouped by the requested dimension."""
    if group_by not in EVENT_GROUP_FIELDS:
        raise ValueError(f"unsupported group_by {group_by!r}; expected one of: {', '.join(EVENT_GROUP_FIELDS)}")
    events = read_events(days=days)
    action_counts = Counter(str(e.get("action") or "unknown") for e in events)
    cat_counts = Counter(str(e.get("category") or "unknown") for e in events)
    group_counts: dict[str, Counter[str]] = {}
    for ev in events:
        key = _group_value(ev, group_by)
        bucket = group_counts.setdefault(key, Counter())
        bucket["total"] += 1
        bucket[str(ev.get("action") or "unknown")] += 1

    rows = [
        {
            "key": k,
            "total": counts["total"],
            "block": counts["block"],
            "ask": counts["ask"],
            "deny": counts["deny"],
            "override": counts["override"],
        }
        for k, counts in sorted(group_counts.items(), key=lambda kv: (-kv[1]["total"], kv[0]))
    ]
    return {
        "days": days,
        "group_by": group_by,
        "total": len(events),
        "by_action": dict(action_counts),
        "by_category": dict(cat_counts),
        "rows": rows,
    }


def prune_events(*, days: int = 30, dry_run: bool = False) -> int:
    """Drop events older than `days` from events.jsonl atomically; return removed count.

    With dry_run=True nothing is written and the count is what would be removed."""
    path = config.events_path()
    with _events_lock():
        all_events = read_events()
        if not all_events:
            return 0
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        kept = [e for e in all_events if (dt := _parse_iso(str(e.get("ts") or ""))) is not None and dt >= cutoff]
        removed = len(all_events) - len(kept)
        if removed > 0 and not dry_run:
            content = "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in kept)
            config.atomic_write_text(path, content, mode=0o600)
        return removed


def save_redacted_prompt(text: str) -> Path:
    """Save redacted prompt text to a 0600 file in the user data directory."""
    config.ensure_data_dir()
    path = config.last_redacted_path()
    config.atomic_write_text(path, text, mode=0o600)
    return path


def record_soft_retry(prompt_text: str, *, window_sec: int = config.DEFAULT_RETRY_WINDOW_SEC) -> None:
    """Persist only the keyed HMAC hash and expiry timestamp for a soft-blocked prompt."""
    state = {
        "hash": prompt_hash(prompt_text),
        "expires_at": time.time() + max(1, window_sec),
    }
    config.ensure_data_dir()
    config.atomic_write_text(config.retry_state_path(), json.dumps(state) + "\n", mode=0o600)


def check_and_clear_retry(prompt_text: str) -> bool:
    """Return True and consume the retry token if the exact same prompt is re-submitted in time."""
    path = config.retry_state_path()
    try:
        raw = path.read_text(encoding="utf-8")
        state = json.loads(raw)
    except (OSError, ValueError):
        return False
    if not isinstance(state, dict):
        return False
    expected = state.get("hash")
    expires_at = state.get("expires_at")
    if not isinstance(expected, str) or not isinstance(expires_at, (int, float)):
        return False
    now = time.time()
    if now > expires_at:
        try:
            path.unlink()
        except OSError:
            pass
        return False
    if hmac.compare_digest(expected, prompt_hash(prompt_text)):
        try:
            path.unlink()
        except OSError:
            pass
        return True
    return False


def log_error(context: str, exc: BaseException) -> None:
    """Best-effort bounded error entry in 0600 errors.log (never raises)."""
    try:
        msg = f"{utc_now_iso()} [{context}] {type(exc).__name__}: {str(exc)[:240]}"
        config.ensure_data_dir()
        boundedlog.append_line(config.errors_log_path(), msg)
    except BaseException:  # noqa: BLE001
        pass


def read_recent_errors(limit: int = 3) -> list[str]:
    """Return up to the last `limit` error lines from errors.log."""
    return boundedlog.tail_lines(config.errors_log_path(), limit)
