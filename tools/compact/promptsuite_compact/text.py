"""Deterministic user prompt and pasted-blob compactor.

Presets:
- safe: normalize whitespace/ANSI and compact pasted logs, stack traces, diffs, and large JSON;
  never edits natural-language prose.
- balanced (default): everything in `safe` plus conservative politeness/filler trimming.
- aggressive: tighter blob truncation limits plus stronger boilerplate/hedge shortening.

Hard protection invariants:
- Fenced source code blocks, inline code (`...`), URLs, file paths, CLI flags (`--flag`),
  and quoted strings are never modified by prose rules.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .filters import (
    collapse_blank_lines,
    collapse_carriage_returns,
    fold_duplicate_lines,
    head_tail_truncate,
    strip_ansi,
)
from .tokens import CompactionResult, measure

_FENCE_RE = re.compile(r"(^```([^\n`]*)\n.*?^```[ \t]*$)", re.MULTILINE | re.DOTALL)
_BLOB_FENCE_LANGS = {"", "text", "txt", "log", "logs", "console", "output", "diff", "patch", "json", "traceback"}

# Protected tokens in prose: inline code, URLs, double/single quoted strings, paths, CLI flags.
_PROTECT_RE = re.compile(
    r"(`[^`\n]+`"
    r"|https?://\S+"
    r'|"[^"\n]+"'
    r"|'[^'\n]+'"
    r"|(?:(?<=\s)|^)(?:--?[A-Za-z0-9][A-Za-z0-9_-]*)"
    r"|(?:(?<=\s)|^)(?:~?/|\./|\.\./)[^\s,;)]+"
    r"|(?:(?<=\s)|^)[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})"
)

# Leading conversational filler stripped in balanced/aggressive presets.
_LEADING_FILLER_RE = re.compile(
    r"^(?:"
    r"(?:hi|hello|hey)(?:\s+there|\s+claude|\s+copilot)?[!,.\s]+"
    r")?(?:"
    r"(?:could|can|would)\s+you\s+(?:please\s+)?(?:help\s+me\s+(?:to\s+)?)?"
    r"|i\s+(?:was\s+wondering\s+if\s+you\s+could|would\s+like\s+you\s+to|want\s+you\s+to|need\s+you\s+to)\s+"
    r"|please\s+"
    r")",
    re.IGNORECASE,
)

# Conservative phrase shortenings (balanced + aggressive).
_BALANCED_PHRASES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bin order to\b", re.IGNORECASE), "to"),
    (re.compile(r"\bdue to the fact that\b", re.IGNORECASE), "because"),
    (re.compile(r"\bat this point in time\b", re.IGNORECASE), "now"),
    (re.compile(r"\bfor the purpose of\b", re.IGNORECASE), "for"),
    (re.compile(r"\bin the event that\b", re.IGNORECASE), "if"),
    (re.compile(r"\bmake sure to\b", re.IGNORECASE), "ensure to"),
    (re.compile(r"\btake a look at\b", re.IGNORECASE), "inspect"),
    (re.compile(r"\bplease let me know if\b", re.IGNORECASE), "note if"),
)

# Extra hedge/boilerplate trims (aggressive only).
_AGGRESSIVE_PHRASES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:basically|actually|honestly|literally|essentially),?\s+", re.IGNORECASE), ""),
    (re.compile(r"\b(?:kind of|sort of)\s+", re.IGNORECASE), ""),
    (re.compile(r"\bi think that\b", re.IGNORECASE), ""),
    (re.compile(r"\bjust wanted to\b", re.IGNORECASE), ""),
    (re.compile(r"\bthank you(?: so much| very much| in advance)?[!.]*\s*$", re.IGNORECASE), ""),
    (re.compile(r"\bthanks(?: a lot| in advance)?[!.]*\s*$", re.IGNORECASE), ""),
)

_TIMESTAMP_LOG_RE = re.compile(
    r"^\s*(?:\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?Z?|\[\d{2}:\d{2}:\d{2}\]|\w{3}\s+\d+\s+\d{2}:\d{2}:\d{2})\s+"
)
_LIB_FRAME_RE = re.compile(r"(?:site-packages|dist-packages|node_modules|/usr/lib/|<frozen |internal/modules)")


def _compact_json_value(val: Any, max_items: int, max_str: int) -> Any:
    if isinstance(val, list):
        if len(val) > max_items:
            kept = [_compact_json_value(v, max_items, max_str) for v in val[:max_items]]
            kept.append(f"... (+{len(val) - max_items} more items)")
            return kept
        return [_compact_json_value(v, max_items, max_str) for v in val]
    if isinstance(val, dict):
        return {k: _compact_json_value(v, max_items, max_str) for k, v in val.items()}
    if isinstance(val, str) and len(val) > max_str:
        return f"{val[:max_str]}... (+{len(val) - max_str} chars)"
    return val


def _try_compact_json_blob(text: str, preset: str) -> str | None:
    stripped = text.strip()
    if len(stripped) < 120 or not stripped.startswith(("{", "[")):
        return None
    try:
        parsed = json.loads(stripped)
    except ValueError:
        return None
    max_items = 5 if preset == "aggressive" else 10
    max_str = 140 if preset == "aggressive" else 240
    shrunk = _compact_json_value(parsed, max_items=max_items, max_str=max_str)
    compact = json.dumps(shrunk, separators=(",", ":"), ensure_ascii=False)
    return compact if len(compact) < len(stripped) else None


def _is_stack_trace(lines: list[str]) -> bool:
    py_hits = sum(1 for ln in lines if ln.lstrip().startswith(('File "', "Traceback (most recent")))
    js_hits = sum(1 for ln in lines if re.match(r"^\s+at\s+\S+", ln))
    return py_hits >= 3 or js_hits >= 4


def _compact_stack_trace(lines: list[str], preset: str) -> tuple[list[str], int]:
    """Collapse repetitive library/runtime stack frames while preserving app frames and error."""
    out: list[str] = []
    omitted = 0
    lib_buf: list[str] = []

    def flush_lib() -> None:
        nonlocal omitted
        if len(lib_buf) >= 3:
            out.append(f"  ... ({len(lib_buf)} library/runtime frames omitted) ...")
            omitted += len(lib_buf)
        else:
            out.extend(lib_buf)
        lib_buf.clear()

    for line in lines:
        if _LIB_FRAME_RE.search(line):
            lib_buf.append(line)
        else:
            flush_lib()
            out.append(line)
    flush_lib()
    cap = 25 if preset == "aggressive" else 45
    truncated, omitted2 = head_tail_truncate(out, cap)
    return truncated, omitted + omitted2


def _is_log_dump(lines: list[str]) -> bool:
    if len(lines) < 6:
        return False
    ts_hits = sum(1 for ln in lines if _TIMESTAMP_LOG_RE.match(ln))
    level_hits = sum(1 for ln in lines if re.search(r"\b(DEBUG|INFO|WARN|WARNING|ERROR|FATAL)\b", ln))
    return ts_hits >= max(4, len(lines) // 2) or level_hits >= max(5, len(lines) // 2)


def _compact_log_dump(lines: list[str], preset: str) -> tuple[list[str], int]:
    """Strip repetitive timestamps/DEBUG chatter and fold duplicate log lines."""
    cleaned: list[str] = []
    omitted = 0
    for line in lines:
        s = _TIMESTAMP_LOG_RE.sub("", line).rstrip()
        if preset == "aggressive" and re.match(r"^(?:DEBUG|TRACE)\b", s):
            omitted += 1
            continue
        cleaned.append(s)
    folded, omitted2 = fold_duplicate_lines(cleaned)
    cap = 30 if preset == "aggressive" else 60
    truncated, omitted3 = head_tail_truncate(collapse_blank_lines(folded), cap)
    return truncated, omitted + omitted2 + omitted3


def _is_unified_diff(lines: list[str]) -> bool:
    return any(ln.startswith("diff --git ") or ln.startswith("@@ ") for ln in lines) and len(lines) >= 8


def _compact_diff_blob(lines: list[str], preset: str) -> tuple[list[str], int]:
    out: list[str] = []
    omitted = 0
    ctx_run = 0
    max_ctx = 1 if preset == "aggressive" else 2
    for line in lines:
        if line.startswith(("diff --git ", "--- ", "+++ ", "@@ ", "+", "-")):
            ctx_run = 0
            out.append(line)
        else:
            ctx_run += 1
            if ctx_run <= max_ctx:
                out.append(line)
            else:
                omitted += 1
    cap = 40 if preset == "aggressive" else 80
    truncated, omitted2 = head_tail_truncate(out, cap)
    return truncated, omitted + omitted2


def _compact_blob(body: str, preset: str) -> tuple[str, int]:
    json_out = _try_compact_json_blob(body, preset)
    if json_out is not None:
        return json_out, max(0, len(body.splitlines()) - len(json_out.splitlines()))
    lines = [ln.rstrip() for ln in body.splitlines()]
    if _is_stack_trace(lines):
        out_lines, omitted = _compact_stack_trace(lines, preset)
        return "\n".join(out_lines), omitted
    if _is_unified_diff(lines):
        out_lines, omitted = _compact_diff_blob(lines, preset)
        return "\n".join(out_lines), omitted
    out_lines, omitted = _compact_log_dump(lines, preset)
    return "\n".join(out_lines), omitted


def _trim_prose_paragraph(paragraph: str, preset: str) -> str:
    """Trim filler/politeness in a single prose paragraph while protecting code/paths/flags/quotes."""
    saved: list[str] = []

    def _stash(match: re.Match[str]) -> str:
        idx = len(saved)
        saved.append(match.group(0))
        return f"\x00P{idx}\x00"

    masked = _PROTECT_RE.sub(_stash, paragraph)
    trimmed = _LEADING_FILLER_RE.sub("", masked).strip()

    for pattern, repl in _BALANCED_PHRASES:
        trimmed = pattern.sub(repl, trimmed)
    if preset == "aggressive":
        for pattern, repl in _AGGRESSIVE_PHRASES:
            trimmed = pattern.sub(repl, trimmed)

    trimmed = re.sub(r"[ \t]{2,}", " ", trimmed).strip()
    if trimmed and trimmed[0].islower() and masked[:1].isupper():
        trimmed = trimmed[0].upper() + trimmed[1:]
    if not trimmed:
        trimmed = masked.strip()

    for idx, token in enumerate(saved):
        trimmed = trimmed.replace(f"\x00P{idx}\x00", token)
    return trimmed


def _process_unquoted_segment(segment: str, preset: str) -> tuple[str, int]:
    """Process text outside fenced code blocks: detect pasted blobs vs prose paragraphs."""
    blocks = re.split(r"\n{2,}", segment)
    out_blocks: list[str] = []
    omitted = 0
    for block in blocks:
        if not block.strip():
            continue
        lines = block.splitlines()
        if (
            _try_compact_json_blob(block, preset) is not None
            or _is_stack_trace(lines)
            or _is_unified_diff(lines)
            or _is_log_dump(lines)
        ):
            compacted_blob, om = _compact_blob(block, preset)
            omitted += om
            out_blocks.append(compacted_blob)
            continue
        folded, om = fold_duplicate_lines([ln.rstrip() for ln in lines])
        omitted += om
        joined = "\n".join(folded).strip()
        if preset == "safe":
            out_blocks.append(joined)
        else:
            # Apply prose trimming per non-list/non-heading line or paragraph
            if len(folded) == 1:
                out_blocks.append(_trim_prose_paragraph(joined, preset))
            else:
                out_lines = [
                    ln if re.match(r"^\s*(?:[-*+]|\d+[.)]|#|>)\s+", ln) else _trim_prose_paragraph(ln, preset)
                    for ln in folded
                ]
                out_blocks.append("\n".join(out_lines))
    return "\n\n".join(out_blocks), omitted


def compact_text(text: str, preset: str = "balanced") -> CompactionResult:
    """Compact a user prompt or pasted blob deterministically under the chosen preset."""
    if preset not in ("safe", "balanced", "aggressive"):
        raise ValueError(f"unknown preset: {preset!r}")
    if not text:
        return measure(text, "", 0)

    cleaned = collapse_carriage_returns(strip_ansi(text))
    fences: list[str] = []
    omitted_total = 0

    def _replace_fence(match: re.Match[str]) -> str:
        nonlocal omitted_total
        full = match.group(1)
        lang = match.group(2).strip().lower()
        idx = len(fences)
        if lang in _BLOB_FENCE_LANGS:
            # Check if the inner body is a recognized log/trace/diff/JSON blob
            inner_lines = full.splitlines()
            if len(inner_lines) >= 3:
                header = inner_lines[0]
                footer = inner_lines[-1]
                body = "\n".join(inner_lines[1:-1])
                if (
                    _try_compact_json_blob(body, preset) is not None
                    or _is_stack_trace(inner_lines[1:-1])
                    or _is_unified_diff(inner_lines[1:-1])
                    or _is_log_dump(inner_lines[1:-1])
                ):
                    compacted_body, om = _compact_blob(body, preset)
                    omitted_total += om
                    fences.append(f"{header}\n{compacted_body}\n{footer}")
                    return f"\n\n\x00FENCE{idx}\x00\n\n"
        # Source code blocks are always preserved 100% verbatim.
        fences.append(full)
        return f"\n\n\x00FENCE{idx}\x00\n\n"

    without_fences = _FENCE_RE.sub(_replace_fence, cleaned)

    # Split around fence markers so prose/blob compaction never corrupts markers
    parts = re.split(r"(\x00FENCE\d+\x00)", without_fences)
    rebuilt: list[str] = []
    for part in parts:
        m = re.fullmatch(r"\x00FENCE(\d+)\x00", part)
        if m:
            rebuilt.append(fences[int(m.group(1))])
        elif part.strip():
            seg, om = _process_unquoted_segment(part, preset)
            omitted_total += om
            if seg:
                rebuilt.append(seg)

    compacted = "\n\n".join(rebuilt)
    if text.endswith("\n") and compacted:
        compacted += "\n"
    return measure(text, compacted, omitted_total)
