"""Spend caps: daily, weekly and monthly USD limits, overall and per repository.

Limits come from `config.json` (`budget set`) and, per repository, from a `.prompt_telemetry.toml`
in the repository root, which wins over the config for that repository:

    [budget]
    daily_usd = 5
    weekly_usd = 20
    monthly_usd = 60

Periods are calendar based in local time: today, this week (from Monday) and this month. Spend is
the API-equivalent USD estimate (Copilot prompts count only where they have a USD price). Budgets
warn (status line, `budget`, `doctor`, `summary`); they never block a prompt.
"""
import os
import tomllib
from datetime import date, timedelta

from . import db, settings

PERIODS = ("daily", "weekly", "monthly")
PERIOD_LABELS = {"daily": "today", "weekly": "this week", "monthly": "this month"}
WARN_AT = 0.8
REPO_FILE = ".prompt_telemetry.toml"
ALL = "(all)"


def period_start(period: str, today: date | None = None) -> str:
    d = today or date.today()
    if period == "weekly":
        d -= timedelta(days=d.weekday())
    elif period == "monthly":
        d = d.replace(day=1)
    return db.local_date_start(d)


def _clean(raw, where: str) -> dict:
    """{period: limit} from a {"daily_usd": 5, ...} mapping; bad values raise ValueError."""
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: budget must be a table of daily_usd / weekly_usd / monthly_usd")
    out = {}
    for key, value in raw.items():
        period = key.removesuffix("_usd")
        if period not in PERIODS:
            raise ValueError(f"{where}: unknown budget key {key!r} (use daily_usd, weekly_usd, monthly_usd)")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
            raise ValueError(f"{where}: {key} must be a number above 0")
        out[period] = float(value)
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
            data = tomllib.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as e:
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
    cur: dict = {} if clear or not isinstance(old, dict) else dict(old)
    for period, value in (("daily", daily), ("weekly", weekly), ("monthly", monthly)):
        if value is None:
            continue
        if value < 0:
            raise ValueError("a budget cannot be negative")
        if value == 0:
            cur.pop(f"{period}_usd", None)
        else:
            cur[f"{period}_usd"] = value
    if repo:
        if cur:
            repos[repo] = cur
        else:
            repos.pop(repo, None)
        cfg["repo_budgets"] = repos
    else:
        cfg["budget"] = cur
    settings.save(cfg)


def _spend_sqlite(conn, start: str, repo: str | None) -> float:
    sql = ("SELECT COALESCE(SUM(p.cost_usd), 0) FROM prompts p LEFT JOIN sessions s ON s.session_id = p.session_id "
           "WHERE p.started_at >= ? AND p.prompt_id NOT LIKE 'cph:%'")
    params: list = [start]
    if repo is not None:
        sql += " AND s.repo = ?"
        params.append(repo)
    return float(conn.execute(sql, params).fetchone()[0])


def _spend_records(records: list, start: str, repo: str | None) -> float:
    return float(sum(r.get("cost_usd") or 0 for r in records
                     if r["started_at"] >= start and (repo is None or r.get("repo") == repo)))


def status(conn=None, cwd: str | None = None, cfg: dict | None = None, today: date | None = None) -> tuple:
    """([row], [problems]); a row is {scope, period, limit, spent, pct, state} with state ok, warn or over.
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
            spent = (_spend_records(records, starts[period], repo) if records is not None
                     else _spend_sqlite(conn, starts[period], repo))
            pct = spent / periods[period]
            rows.append({"scope": scope, "period": period, "limit": periods[period], "spent": round(spent, 2),
                         "pct": round(pct * 100), "state": "over" if pct >= 1 else "warn" if pct >= WARN_AT else "ok"})
    return rows, problems


def worst(rows: list) -> dict | None:
    """The row closest to (or furthest over) its limit, if any is at warn or over."""
    flagged = [r for r in rows if r["state"] != "ok"]
    return max(flagged, key=lambda r: r["pct"]) if flagged else None


def short(row: dict) -> str:
    """Status-line text, e.g. '⚠ daily $5.20/$5' or 'weekly 85%'."""
    scope = "" if row["scope"] == ALL else f"{row['scope']} "
    if row["state"] == "over":
        return f"⚠ {scope}{row['period']} ${row['spent']:.2f}/${row['limit']:g}"
    return f"{scope}{row['period']} budget {row['pct']}%"
