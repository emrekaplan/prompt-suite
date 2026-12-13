"""Content-aware, stdlib-only token estimator.

Prose, identifiers, code punctuation, JSON, numbers, whitespace, and CJK are scored
separately. The result is an estimate, never an exact tokenizer count; a calibration
factor (clamped to [0.65, 1.50]) corrects for the user's own observed drift.
"""

from __future__ import annotations

import math
import re

FACTOR_MIN = 0.65
FACTOR_MAX = 1.50

_TOKEN = re.compile(
    r"(?P<cjk>[぀-ヿ㐀-䶿一-鿿가-힯]+)"
    r"|(?P<num>\d+(?:[.,]\d+)*)"
    r"|(?P<word>[^\W\d]\w*)"
    r"|(?P<ws>\s+)"
    r"|(?P<punct>[^\w\s]+)"
)
_PARTS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^\W_]+")
_CAMEL = re.compile(r"[a-z][A-Z]")


def clamp_factor(value: float) -> float:
    """Clamp a calibration factor into the allowed range."""
    return max(FACTOR_MIN, min(FACTOR_MAX, value))


def _word_tokens(word: str) -> float:
    if "_" in word or _CAMEL.search(word) or any(c.isdigit() for c in word):
        return float(sum(math.ceil(len(p) / 4) for p in _PARTS.findall(word)))
    return float(math.ceil(len(word) / 6))


def raw_tokens(text: str) -> float:
    """Return the uncalibrated token estimate for `text`."""
    total = 0.0
    for m in _TOKEN.finditer(text):
        kind = m.lastgroup
        chunk = m.group()
        if kind == "cjk":
            total += len(chunk)
        elif kind == "num":
            total += math.ceil(len(chunk.replace(",", "").replace(".", "")) / 3)
        elif kind == "word":
            total += _word_tokens(chunk)
        elif kind == "ws":
            # Single spaces fold into the neighbouring word; newlines and indents cost one.
            total += 1 if ("\n" in chunk or len(chunk) > 1) else 0
        else:
            total += math.ceil(len(chunk) * 0.75)
    return total


def estimate_tokens(text: str, factor: float = 1.0) -> int:
    """Estimate tokens for `text`, scaled by a clamped calibration factor."""
    if not text:
        return 0
    return max(1, round(raw_tokens(text) * clamp_factor(factor)))
