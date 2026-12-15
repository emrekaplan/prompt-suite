"""Read-only collection of actual token usage (Claude transcripts, Copilot OTel files)."""

from __future__ import annotations

import json
import os
import sqlite3
from typing import Any

from . import store

TAIL_BYTES = 512 * 1024
_USAGE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def _tail_lines(path: str) -> list[dict[str, Any]]:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - TAIL_BYTES))
            data = f.read()
    except OSError:
        return []
    out = []
    for line in data.decode("utf-8", "replace").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def _usage(rec: dict[str, Any]) -> dict[str, int] | None:
    msg = rec.get("message")
    usage = msg.get("usage") if isinstance(msg, dict) else None
    if rec.get("type") != "assistant" or not isinstance(usage, dict) or rec.get("isSidechain"):
        return None
    return {k: int(usage[k]) if isinstance(usage.get(k), int) else 0 for k in _USAGE_KEYS}


def session_fill(path: str | None) -> int | None:
    """Context fill (input + cache) of the latest assistant message, if known."""
    if not path:
        return None
    for rec in reversed(_tail_lines(path)):
        use = _usage(rec)
        if use:
            return use["input_tokens"] + use["cache_creation_input_tokens"] + use["cache_read_input_tokens"]
    return None


def _is_user_prompt(rec: dict[str, Any]) -> bool:
    if rec.get("type") != "user" or rec.get("isSidechain"):
        return False
    msg = rec.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, str):
        return True
    return isinstance(content, list) and not any(
        isinstance(c, dict) and c.get("type") == "tool_result" for c in content
    )


def turn_actuals(path: str | None) -> dict[str, int] | None:
    """Sum usage for assistant messages since the last real user prompt."""
    if not path:
        return None
    recs = _tail_lines(path)
    start = max((i for i, r in enumerate(recs) if _is_user_prompt(r)), default=-1)
    by_id: dict[str, dict[str, int]] = {}
    for n, rec in enumerate(recs[start + 1 :]):
        use = _usage(rec)
        if use:
            msg_id = str(rec["message"].get("id") or f"n{n}")
            by_id[msg_id] = use
    if not by_id:
        return None
    uses = list(by_id.values())
    return {
        "fresh": sum(u["input_tokens"] + u["cache_creation_input_tokens"] for u in uses),
        "cached": uses[0]["cache_read_input_tokens"],
        "out": sum(u["output_tokens"] for u in uses),
    }


def _span_attrs(rec: dict[str, Any]) -> dict[str, Any]:
    for holder in (rec, rec.get("span")):
        attrs = holder.get("attributes") if isinstance(holder, dict) else None
        if isinstance(attrs, dict):
            return attrs
    return {}


def read_otel(conn: sqlite3.Connection, path: str | None) -> dict[str, int] | None:
    """Read new Copilot OTel JSONL records since the stored offset (never truncates)."""
    if not path:
        return None
    try:
        st = os.stat(path)
        inode, offset = store.get_offset(conn, path)
        if inode != st.st_ino or offset > st.st_size:
            offset = 0
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
    except OSError:
        return None
    # Only consume complete lines so a half-written record is retried next time.
    end = data.rfind(b"\n") + 1
    store.set_offset(conn, path, st.st_ino, offset + end)
    fresh = out = 0
    for line in data[:end].decode("utf-8", "replace").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        attrs = _span_attrs(rec) if isinstance(rec, dict) else {}
        for key in ("gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens"):
            if isinstance(attrs.get(key), int):
                if "input" in key:
                    fresh += attrs[key]
                else:
                    out += attrs[key]
    if not (fresh or out):
        return None
    return {"fresh": fresh, "cached": 0, "out": out}
