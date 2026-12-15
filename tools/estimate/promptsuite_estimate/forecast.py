"""Pre-flight full-turn forecast: input breakdown plus an output/tool-loop range."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import discover, tokens

TASKS = ("qa", "edit", "debug", "review", "refactor", "plan")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
EFFORT_MULT = {"low": 0.6, "medium": 1.0, "high": 1.6, "xhigh": 2.4, "max": 3.5}
# task -> (answer output tokens, tool-loop iterations, tokens added per loop iteration)
PROFILES = {
    "qa": (500, 0, 0),
    "edit": (900, 4, 1_800),
    "debug": (1_100, 6, 2_200),
    "review": (1_400, 3, 2_500),
    "refactor": (1_200, 8, 2_000),
    "plan": (1_800, 2, 1_500),
}
_RULES = (
    ("debug", r"\b(fix|bug|error|fail\w*|traceback|crash\w*|broken|exception)\b"),
    ("review", r"\b(review|audit|critique|inspect)\b"),
    ("refactor", r"\b(refactor|rename|restructure|clean ?up|simplify)\b"),
    ("plan", r"\b(plan|design|propose|outline|architecture|roadmap)\b"),
    ("edit", r"\b(add|implement|write|create|update|change|build|modify|remove|delete)\b"),
)
_LOW_SPREAD, _HIGH_SPREAD = 0.5, 2.2


def classify(prompt: str) -> str:
    """Deterministically classify a prompt into one of TASKS (default: qa)."""
    low = prompt.lower()
    for task, pattern in _RULES:
        if re.search(pattern, low):
            return task
    return "qa"


def output_range(task: str, effort: str, cal: dict[str, Any]) -> dict[str, int]:
    """Predict output + tool-loop tokens as a low/mid/high range."""
    out, loops, per_loop = PROFILES[task]
    mid = (out + loops * per_loop) * EFFORT_MULT[effort]
    if cal.get("n", 0) >= 1:
        low, high = mid * cal["out_p20"], mid * cal["out_p80"]
        mid = mid * cal["out_p50"]
        low, high = min(low, mid), max(high, mid)
    else:
        low, high = mid * _LOW_SPREAD, mid * _HIGH_SPREAD
    return {"low": round(low), "mid": round(mid), "high": round(high)}


def _resolve_mention(cwd: Path, name: str) -> str:
    if len(name) > 255 or any(len(part) > 255 for part in Path(name).parts):
        return name
    candidate = cwd / name
    try:
        if candidate.is_file():
            return str(candidate)
    except OSError:
        pass
    return name


def build(
    prompt: str,
    *,
    host: str,
    root: Path,
    cwd: Path,
    window: int,
    cal: dict[str, Any],
    session_fill: int | None = None,
    files: list[str] | None = None,
    extra_text: str = "",
    task: str | None = None,
    effort: str = "medium",
    mcp_tokens: int = discover.MCP_SERVER_TOKENS,
) -> dict[str, Any]:
    """Assemble the full report dict for one prospective turn."""
    factor = float(cal.get("token_factor", 1.0))
    names = [
        _resolve_mention(cwd, n)
        for n in discover.mentioned_paths(prompt) + list(files or [])
    ]
    prompt_tokens = tokens.estimate_tokens(prompt, factor)
    file_total, items = discover.file_tokens(root, names, factor)
    extra_tokens = tokens.estimate_tokens(extra_text, factor)
    refs = [i["name"] for i in items]
    context = discover.host_context(host, root, cwd, factor=factor, referenced=refs, mcp_tokens=mcp_tokens)
    context_total = sum(i["tokens"] for i in context)
    # A live session fill already includes the always-on context, so count only one of them.
    cached = session_fill if session_fill is not None else context_total
    fresh = prompt_tokens + file_total + extra_tokens
    task = task or classify(prompt)
    out = output_range(task, effort, cal)
    turn = {k: cached + fresh + v for k, v in out.items()}
    pct = {k: round(100.0 * v / window, 1) for k, v in turn.items()}
    return {
        "host": host,
        "task": task,
        "effort": effort,
        "window": window,
        "input": {
            "prompt": prompt_tokens,
            "files": file_total,
            "diff": extra_tokens,
            "fresh": fresh,
            "cached": cached,
            "cached_source": "session" if session_fill is not None else "host-context",
            "context": context_total,
        },
        "items": items + context,
        "output": out,
        "turn": turn,
        "pct": pct,
        "calibration": {"scope": cal.get("scope", "default"), "n": cal.get("n", 0), "token_factor": round(factor, 3)},
    }


def breaches(report: dict[str, Any], thresholds: dict[str, int]) -> list[str]:
    """List which advisory thresholds the report crosses."""
    found = []
    if report["pct"]["mid"] >= thresholds["fill"]:
        found.append(f"context fill ~{report['pct']['mid']}% (limit {thresholds['fill']}%)")
    if report["turn"]["mid"] >= thresholds["turn"]:
        found.append(f"turn ~{fmt(report['turn']['mid'])} tokens (limit {fmt(thresholds['turn'])})")
    if report["input"]["fresh"] >= thresholds["fresh"]:
        found.append(f"fresh input ~{fmt(report['input']['fresh'])} (limit {fmt(thresholds['fresh'])})")
    return found


def fmt(n: int | float) -> str:
    n = int(n)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def summary(report: dict[str, Any]) -> str:
    """One-line advisory text for banners and the statusline."""
    t, o = report["turn"], report["output"]
    return (
        f"promptsuite-estimate: turn ~{fmt(t['mid'])} tokens ({fmt(t['low'])}-{fmt(t['high'])}), "
        f"~{report['pct']['mid']}% of {fmt(report['window'])} window; "
        f"input {fmt(report['input']['cached'])} cached + {fmt(report['input']['fresh'])} fresh, "
        f"output+tools ~{fmt(o['mid'])} [{report['task']}/{report['effort']}, est.]"
    )
