"""Token caps: daily, weekly and monthly token limits, overall and per repository.

Limits come from `config.json` (`budget set`) and, per repository, from a `.promptsuite_telemetry.toml`
in the repository root, which wins over the config for that repository:

    [budget]
    daily_tokens = 2_000_000
    weekly_tokens = 10_000_000
    monthly_tokens = 40_000_000

Periods are calendar based in local time: today, this week (from Monday) and this month. Usage is
total tokens (input + output + cache reads + cache writes) over every client. Budgets warn (status
line, `budget`, `doctor`, `summary`); they never block a prompt.
"""
from __future__ import annotations

import math
import os
import re
import sys
from datetime import date, timedelta

from . import db, settings

PERIODS = ("daily", "weekly", "monthly")
PERIOD_LABELS = {"daily": "today", "weekly": "this week", "monthly": "this month"}
WARN_AT = 0.8
REPO_FILE = ".promptsuite_telemetry.toml"
ALL = "(all)"

_TOML_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_TOML_INT_RE = re.compile(r"^[+-]?\d(?:_?\d)*$")
_TOML_FLOAT_RE = re.compile(r"^[+-]?\d(?:_?\d)*(?:\.\d(?:_?\d)*)?(?:[eE][+-]?\d(?:_?\d)*)?$")


def _strip_toml_comment(line: str) -> str:
    quote: str | None = None
    escaped = False
    for idx, ch in enumerate(line):
        if quote is not None:
            if escaped:
                escaped = False
            elif quote == '"' and ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "#":
            return line[:idx]
    if quote is not None:
        raise ValueError("unterminated string")
    return line


def _parse_toml_scalar(raw: str) -> object:
    if not raw:
        raise ValueError("empty value")
    if raw[0] == '"' and raw[-1] == '"':
        return raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if raw[0] == "'" and raw[-1] == "'":
        return raw[1:-1]
    if raw == "true":
        return True
    if raw == "false":
        return False
    if raw in ("inf", "+inf", "-inf", "nan", "+nan", "-nan"):
        return float(raw)
    if _TOML_INT_RE.fullmatch(raw):
        return int(raw.replace("_", ""))
    if _TOML_FLOAT_RE.fullmatch(raw):
        return float(raw.replace("_", ""))
    raise ValueError(f"unsupported TOML value: {raw!r}")


def _parse_simple_toml(text: str) -> dict:
    root: dict = {}
    current: dict = root
    for lineno, raw_line in enumerate(text.splitlines(), 1):
        line = _strip_toml_comment(raw_line).strip()
        if not line:
            continue
        if line.startswith("["):
            if not line.endswith("]") or line.startswith("[["):
                raise ValueError(f"line {lineno}: invalid table header")
            parts = [p.strip() for p in line[1:-1].split(".")]
            if not all(_TOML_KEY_RE.fullmatch(p) for p in parts):
                raise ValueError(f"line {lineno}: invalid table name")
            target = root
            for part in parts:
                nxt = target.setdefault(part, {})
                if not isinstance(nxt, dict):
                    raise ValueError(f"line {lineno}: {part!r} is not a table")
                target = nxt
            current = target
            continue
        if "=" not in line:
            raise ValueError(f"line {lineno}: expected key = value")
        key, val = (s.strip() for s in line.split("=", 1))
        if not _TOML_KEY_RE.fullmatch(key):
            raise ValueError(f"line {lineno}: invalid key {key!r}")
        if key in current:
            raise ValueError(f"line {lineno}: duplicate key {key!r}")
        current[key] = _parse_toml_scalar(val)
    return root


def _load_toml(raw: bytes) -> dict:
    if sys.version_info >= (3, 11):
        import tomllib

        return tomllib.loads(raw.decode("utf-8"))
    return _parse_simple_toml(raw.decode("utf-8"))


def period_start(period: str, today: date | None = None) -> str:
    d = today or date.today()
    if period == "weekly":
        d -= timedelta(days=d.weekday())
    elif period == "monthly":
        d = d.replace(day=1)
    return db.local_date_start(d)


def _clean(raw, where: str) -> dict:
    """{period: limit} from a {"daily_tokens": 2000000, ...} mapping; bad values raise ValueError."""
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: budget must be a table of daily_tokens / weekly_tokens / monthly_tokens")
    out = {}
    for key, value in raw.items():
        period = key.removesuffix("_tokens")
        if key.endswith("_usd"):
            raise ValueError(f"{where}: {key} is no longer supported; budgets are in tokens since 2.0.0 "
                             "(daily_tokens, weekly_tokens, monthly_tokens)")
        if period not in PERIODS or period == key:
            raise ValueError(f"{where}: unknown budget key {key!r} (use daily_tokens, weekly_tokens, monthly_tokens)")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or int(value) < 1:
            raise ValueError(f"{where}: {key} must be a whole number of tokens, at least 1")
        out[period] = int(value)
    return out


def repo_root(cwd: str | None) -> str | None:
    """Nearest directory at or above cwd that holds .git."""
    if not cwd:
        return None
    d = os.path.abspath(cwd)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def repo_file_limits(root: str) -> dict:
    path = os.path.join(root, REPO_FILE)
    try:
        with open(path, "rb") as f:
            data = _load_toml(f.read())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f"{path}: {e}") from e
    return _clean(data.get("budget", {}), path)


def limits(cwd: str | None = None, cfg: dict | None = None) -> tuple[dict, list]:
    """({scope: {period: limit}}, [problems]). Scope is ALL or a repository name. Problems (a bad
    config entry or repo file) are reported, and that entry is ignored."""
    cfg = settings.load() if cfg is None else cfg
    out: dict = {}
    problems = []
    try:
        if cfg.get("budget"):
            out[ALL] = _clean(cfg["budget"], "config.json budget")
    except ValueError as e:
        problems.append(str(e))
    repos = cfg.get("repo_budgets") or {}
    for name, raw in (repos.items() if isinstance(repos, dict) else []):
        try:
            if raw:
                out[name] = _clean(raw, f"config.json repo_budgets.{name}")
        except ValueError as e:
            problems.append(str(e))
    root = repo_root(cwd)
    if root:
        try:
            file_limits = repo_file_limits(root)
            if file_limits:
                out[os.path.basename(root)] = file_limits
        except ValueError as e:
            problems.append(str(e))
    return out, problems


def set_limits(daily=None, weekly=None, monthly=None, repo: str | None = None, clear=False):
    """Set limits (0 removes one); with clear, remove all limits for that scope."""
    cfg = settings.load()
    repos: dict = cfg["repo_budgets"] if isinstance(cfg.get("repo_budgets"), dict) else {}
    old = repos.get(repo) if repo else cfg.get("budget")
    cur: dict = {} if clear or not isinstance(old, dict) else {k: v for k, v in old.items() if k.endswith("_tokens")}
    for period, value in (("daily", daily), ("weekly", weekly), ("monthly", monthly)):
        if value is None:
            continue
        if value < 0:
            raise ValueError("a budget cannot be negative")
        if value == 0:
            cur.pop(f"{period}_tokens", None)
        else:
            cur[f"{period}_tokens"] = int(value)
    if repo:
        if cur:
            repos[repo] = cur
        else:
            repos.pop(repo, None)
        cfg["repo_budgets"] = repos
    else:
        cfg["budget"] = cur
    settings.save(cfg)


_TOTAL = "p.input_tokens + p.output_tokens + p.cache_read_tokens + p.cache_write_tokens"


def _used_sqlite(conn, start: str, repo: str | None) -> int:
    sql = (f"SELECT COALESCE(SUM({_TOTAL}), 0) FROM prompts p LEFT JOIN sessions s ON s.session_id = p.session_id "
           "WHERE p.started_at >= ? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')")
    params: list = [start]
    if repo is not None:
        sql += " AND s.repo = ?"
        params.append(repo)
    return int(conn.execute(sql, params).fetchone()[0])


def record_tokens(r: dict) -> int:
    return sum(int(r.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"))


def _used_records(records: list, start: str, repo: str | None) -> int:
    return sum(record_tokens(r) for r in records
               if r["started_at"] >= start and (repo is None or r.get("repo") == repo))


def status(conn=None, cwd: str | None = None, cfg: dict | None = None, today: date | None = None) -> tuple:
    """([row], [problems]); a row is {scope, period, limit, used, pct, state} with state ok, warn or over.
    `conn` is a SQLite connection, or None to read prompts.jsonl."""
    lim, problems = limits(cwd, cfg)
    if not lim:
        return [], problems
    starts = {p: period_start(p, today) for p in PERIODS}
    records = None
    if conn is None:
        from .jsonl_store import read_records
        records = read_records(min(starts.values()))
    rows = []
    for scope, periods in lim.items():
        repo = None if scope == ALL else scope
        for period in PERIODS:
            if period not in periods:
                continue
            used = (_used_records(records, starts[period], repo) if records is not None
                    else _used_sqlite(conn, starts[period], repo))
            pct = used / periods[period]
            rows.append({"scope": scope, "period": period, "limit": periods[period], "used": used,
                         "pct": round(pct * 100), "state": "over" if pct >= 1 else "warn" if pct >= WARN_AT else "ok"})
    return rows, problems


def worst(rows: list) -> dict | None:
    """The row closest to (or furthest over) its limit, if any is at warn or over."""
    flagged = [r for r in rows if r["state"] != "ok"]
    return max(flagged, key=lambda r: r["pct"]) if flagged else None


def tokens(n: float) -> str:
    """Compact token count: 950, 12.3K, 4.5M, 1.2B."""
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= size:
            return f"{n / size:.1f}{unit}"
    return str(int(n))


def short(row: dict) -> str:
    """Status-line text, e.g. '⚠ daily 2.3M/2.0M tok' or 'weekly budget 85%'."""
    scope = "" if row["scope"] == ALL else f"{row['scope']} "
    if row["state"] == "over":
        return f"⚠ {scope}{row['period']} {tokens(row['used'])}/{tokens(row['limit'])} tok"
    return f"{scope}{row['period']} budget {row['pct']}%"
