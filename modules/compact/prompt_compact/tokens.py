"""Deterministic token estimation and compaction savings helpers."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class CompactionResult:
    """Result of compacting a piece of text or command output."""

    text: str
    chars_in: int
    chars_out: int
    lines_in: int
    lines_out: int
    tokens_in: int
    tokens_out: int
    omitted_lines: int = 0

    @property
    def chars_saved(self) -> int:
        return max(0, self.chars_in - self.chars_out)

    @property
    def tokens_saved(self) -> int:
        return max(0, self.tokens_in - self.tokens_out)

    @property
    def pct_saved(self) -> float:
        if self.tokens_in <= 0:
            return 0.0
        return round(100.0 * self.tokens_saved / self.tokens_in, 1)


def estimate_tokens(text: str) -> int:
    """Estimate token count deterministically (~4 chars per token, zero deps)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def count_lines(text: str) -> int:
    """Count logical lines in text (0 for empty string)."""
    if not text:
        return 0
    return len(text.splitlines())


def measure(original: str, compacted: str, omitted_lines: int = 0) -> CompactionResult:
    """Build a CompactionResult comparing original and compacted text."""
    return CompactionResult(
        text=compacted,
        chars_in=len(original),
        chars_out=len(compacted),
        lines_in=count_lines(original),
        lines_out=count_lines(compacted),
        tokens_in=estimate_tokens(original),
        tokens_out=estimate_tokens(compacted),
        omitted_lines=max(0, omitted_lines),
    )


def format_tokens(n: int) -> str:
    """Format a token count compactly (e.g. 840, 12.4K, 1.2M)."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)
