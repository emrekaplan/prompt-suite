"""Read-only cross-tool data collector for the unified PromptSuite dashboard."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .. import __version__, paths, registry

_DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _date_axis(days: int) -> list[str]:
    today = date.today()
    return [(today - timedelta(days=n)).isoformat() for n in range(days - 1, -1, -1)]


def _local_day_cutoff_ts(days: int) -> float:
    start = date.today() - timedelta(days=days - 1)
    return time.mktime(start.timetuple())


def _local_day_start_iso(days: int) -> str:
    ts = _local_day_cutoff_ts(days)
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_day_from_iso(iso_ts: str | None) -> str:
    if not iso_ts:
        return ""
    try:
        clean = iso_ts[:-1] + "+00:00" if iso_ts.endswith("Z") else iso_ts
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.date().isoformat()
    except ValueError:
        m = _DATE_PREFIX_RE.match(iso_ts)
        return m.group(1) if m else ""


def _percentile(values: list[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, math.ceil(pct * len(ordered)) - 1)
    return ordered[idx]


def _ro_connect(db_file: Path) -> sqlite3.Connection | None:
    if not db_file.exists():
        return None
    try:
        return sqlite3.connect(f"{db_file.resolve().as_uri()}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return None


def _empty_telemetry(mod_info: dict[str, Any]) -> dict[str, Any]:
    return {
        "available": False,
        "installed": bool(mod_info.get("installed")),
        "enabled": bool(mod_info.get("enabled")),
        "source": "none",
        "prompts": 0,
        "tokens_used": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_input_total": 0,
        "cache_hit_pct": None,
        "ai_units": 0.0,
        "latency_p50_ms": None,
        "latency_p95_ms": None,
        "tool_calls": 0,
        "tool_known": 0,
        "tool_failures": 0,
        "tool_failure_pct": None,
        "failed_turns": 0,
        "budgets": [],
        "daily": {},
        "repos": [],
        "models": [],
        "router": {
            "routed_prompts": 0,
            "unrouted_prompts": 0,
            "routed_pct": None,
            "escalated": 0,
            "escalation_pct": None,
            "tiers": {},
            "strategies": {},
        },
    }


def _budget_period_iso(period: str) -> str:
    d = date.today()
    if period == "weekly":
        d -= timedelta(days=d.weekday())
    elif period == "monthly":
        d = d.replace(day=1)
    return datetime.fromtimestamp(time.mktime(d.timetuple()), tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _read_telemetry_budgets(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    cfg, _ = registry._read_json_obj(paths.telemetry_home() / "config.json")
    if not cfg:
        return []
    scopes: dict[str, Any] = {}
    if isinstance(cfg.get("budget"), dict):
        scopes["(all)"] = cfg["budget"]
    repo_budgets = cfg.get("repo_budgets")
    if isinstance(repo_budgets, dict):
        for rname, rcfg in repo_budgets.items():
            if isinstance(rcfg, dict):
                scopes[str(rname)] = rcfg
    out: list[dict[str, Any]] = []
    for scope, table in scopes.items():
        for period in ("daily", "weekly", "monthly"):
            raw_limit = table.get(f"{period}_tokens")
            if not isinstance(raw_limit, int) or isinstance(raw_limit, bool) or raw_limit < 1:
                continue
            since = _budget_period_iso(period)
            if scope == "(all)":
                row = conn.execute(
                    """SELECT COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens + cache_write_tokens), 0)
                       FROM prompts WHERE started_at >= ? AND NOT (prompt_id LIKE 'cph:%' AND status = 'open')""",
                    (since,),
                ).fetchone()
            else:
                row = conn.execute(
                    """SELECT COALESCE(SUM(p.input_tokens + p.output_tokens + p.cache_read_tokens + p.cache_write_tokens), 0)
                       FROM prompts p LEFT JOIN sessions s ON s.session_id = p.session_id
                       WHERE p.started_at >= ? AND s.repo = ?
                         AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')""",
                    (since, scope),
                ).fetchone()
            used = int(row[0] or 0) if row else 0
            out.append(
                {
                    "scope": scope,
                    "period": period,
                    "limit": raw_limit,
                    "used": used,
                    "pct": round(100.0 * used / raw_limit, 1),
                }
            )
    return out


def _finalize_router_stats(
    routed: int,
    unrouted: int,
    escalated: int,
    tiers_acc: dict[str, dict[str, int]],
    strategies: dict[str, int],
) -> dict[str, Any]:
    total = routed + unrouted
    tiers_out: dict[str, dict[str, Any]] = {}
    for tier, acc in sorted(tiers_acc.items()):
        cnt = acc["prompts"]
        tiers_out[tier] = {
            "prompts": cnt,
            "avg_in": round(acc["input"] / cnt) if cnt else 0,
            "avg_out": round(acc["output"] / cnt) if cnt else 0,
            "escalated": acc["escalated"],
        }
    return {
        "routed_prompts": routed,
        "unrouted_prompts": unrouted,
        "routed_pct": round(100.0 * routed / total, 1) if total else None,
        "escalated": escalated,
        "escalation_pct": round(100.0 * escalated / routed, 1) if routed else None,
        "tiers": tiers_out,
        "strategies": dict(sorted(strategies.items())),
    }


def _collect_telemetry_jsonl(days: int, mod_info: dict[str, Any]) -> dict[str, Any]:
    out = _empty_telemetry(mod_info)
    jpath = paths.telemetry_home() / "prompts.jsonl"
    if not jpath.is_file():
        return out
    since = _local_day_start_iso(days)
    latencies: list[int] = []
    daily: dict[str, dict[str, Any]] = {}
    repos_acc: dict[str, dict[str, Any]] = {}
    models_acc: dict[str, dict[str, Any]] = {}
    tiers_acc: dict[str, dict[str, int]] = {}
    strategies: dict[str, int] = {}
    routed = unrouted = escalated = 0
    cache_read = cache_in_total = 0

    try:
        lines = jpath.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out

    out["available"] = True
    out["source"] = "jsonl"
    for line in lines:
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        started = str(rec.get("started_at") or "")
        pid = str(rec.get("prompt_id") or "")
        status = str(rec.get("status") or "")
        if started < since or (pid.startswith("cph:") and status == "open"):
            continue

        tin = int(rec.get("input_tokens") or 0)
        tout = int(rec.get("output_tokens") or 0)
        cread = int(rec.get("cache_read_tokens") or 0)
        cwrite = int(rec.get("cache_write_tokens") or 0)
        total_tok = tin + tout + cread + cwrite
        aiu = float(rec.get("ai_units") or 0.0)
        tools = int(rec.get("tool_call_count") or 0)

        out["prompts"] += 1
        out["tokens_used"] += total_tok
        out["output_tokens"] += tout
        out["ai_units"] += aiu
        out["tool_calls"] += tools
        if status == "error":
            out["failed_turns"] += 1
        lat = rec.get("latency_ms")
        if isinstance(lat, int) and not isinstance(lat, bool):
            latencies.append(lat)
        cache_read += cread
        cache_in_total += tin + cread + cwrite

        day = _local_day_from_iso(started)
        if day:
            d = daily.setdefault(
                day, {"prompts": 0, "tokens_used": 0, "cread": 0, "cin": 0, "cache_hit_pct": None}
            )
            d["prompts"] += 1
            d["tokens_used"] += total_tok
            d["cread"] += cread
            d["cin"] += tin + cread + cwrite
            d["cache_hit_pct"] = round(100.0 * d["cread"] / d["cin"], 1) if d["cin"] else None

        repo = str(rec.get("repo") or "(unknown)")
        r_ent = repos_acc.setdefault(
            repo, {"repo": repo, "prompts": 0, "tokens_used": 0, "output_tokens": 0, "ai_units": 0.0}
        )
        r_ent["prompts"] += 1
        r_ent["tokens_used"] += total_tok
        r_ent["output_tokens"] += tout
        r_ent["ai_units"] += aiu

        model = str(rec.get("model") or "(none)")
        m_ent = models_acc.setdefault(
            model, {"model": model, "prompts": 0, "tokens_used": 0, "output_tokens": 0}
        )
        m_ent["prompts"] += 1
        m_ent["tokens_used"] += total_tok
        m_ent["output_tokens"] += tout

        tier = rec.get("route_tier")
        if tier:
            routed += 1
            esc = 1 if rec.get("route_escalated") else 0
            escalated += esc
            t_ent = tiers_acc.setdefault(
                str(tier), {"prompts": 0, "input": 0, "output": 0, "escalated": 0}
            )
            t_ent["prompts"] += 1
            t_ent["input"] += tin + cread + cwrite
            t_ent["output"] += tout
            t_ent["escalated"] += esc
            strat = str(rec.get("route_strategy") or "default")
            strategies[strat] = strategies.get(strat, 0) + 1
        else:
            unrouted += 1

    out["cache_read_tokens"] = cache_read
    out["cache_input_total"] = cache_in_total
    out["cache_hit_pct"] = round(100.0 * cache_read / cache_in_total, 1) if cache_in_total else None
    out["ai_units"] = round(out["ai_units"], 2)
    out["latency_p50_ms"] = _percentile(latencies, 0.5)
    out["latency_p95_ms"] = _percentile(latencies, 0.95)
    for d in daily.values():
        d.pop("cread", None)
        d.pop("cin", None)
    out["daily"] = daily
    out["repos"] = sorted(repos_acc.values(), key=lambda x: (-x["tokens_used"], x["repo"]))
    out["models"] = sorted(models_acc.values(), key=lambda x: (-x["tokens_used"], x["model"]))
    out["router"] = _finalize_router_stats(routed, unrouted, escalated, tiers_acc, strategies)
    return out


def _collect_telemetry(days: int, mod_info: dict[str, Any]) -> dict[str, Any]:
    conn = _ro_connect(paths.telemetry_home() / "prompt-telemetry.db")
    if conn is None:
        return _collect_telemetry_jsonl(days, mod_info)

    out = _empty_telemetry(mod_info)
    since = _local_day_start_iso(days)
    try:
        summary = conn.execute(
            """SELECT COUNT(*),
                      COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens + cache_write_tokens), 0),
                      COALESCE(SUM(output_tokens), 0),
                      COALESCE(SUM(cache_read_tokens), 0),
                      COALESCE(SUM(input_tokens + cache_read_tokens + cache_write_tokens), 0),
                      COALESCE(SUM(ai_units), 0.0),
                      SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END)
               FROM prompts
               WHERE started_at >= ? AND NOT (prompt_id LIKE 'cph:%' AND status = 'open')""",
            (since,),
        ).fetchone()
        latencies = [
            int(r[0])
            for r in conn.execute(
                """SELECT latency_ms FROM prompts
                   WHERE started_at >= ? AND latency_ms IS NOT NULL
                     AND NOT (prompt_id LIKE 'cph:%' AND status = 'open')""",
                (since,),
            )
        ]
        tool_row = conn.execute(
            """SELECT COUNT(*),
                      SUM(CASE WHEN t.status IN ('ok', 'error') THEN 1 ELSE 0 END),
                      SUM(CASE WHEN t.status = 'error' THEN 1 ELSE 0 END)
               FROM tool_calls t JOIN prompts p ON p.prompt_id = t.prompt_id
               WHERE p.started_at >= ? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')""",
            (since,),
        ).fetchone()
        daily_rows = conn.execute(
            """SELECT date(started_at, 'localtime') AS d,
                      COUNT(*),
                      COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens + cache_write_tokens), 0),
                      COALESCE(SUM(cache_read_tokens), 0),
                      COALESCE(SUM(input_tokens + cache_read_tokens + cache_write_tokens), 0)
               FROM prompts
               WHERE started_at >= ? AND NOT (prompt_id LIKE 'cph:%' AND status = 'open')
               GROUP BY d ORDER BY d""",
            (since,),
        ).fetchall()
        repo_rows = conn.execute(
            """SELECT COALESCE(s.repo, '(unknown)') AS r,
                      COUNT(*),
                      COALESCE(SUM(p.input_tokens + p.output_tokens + p.cache_read_tokens + p.cache_write_tokens), 0),
                      COALESCE(SUM(p.output_tokens), 0),
                      COALESCE(SUM(p.ai_units), 0.0)
               FROM prompts p LEFT JOIN sessions s ON s.session_id = p.session_id
               WHERE p.started_at >= ? AND NOT (p.prompt_id LIKE 'cph:%' AND p.status = 'open')
               GROUP BY r ORDER BY 3 DESC, r ASC""",
            (since,),
        ).fetchall()
        model_rows = conn.execute(
            """SELECT COALESCE(model, '(none)') AS m,
                      COUNT(*),
                      COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens + cache_write_tokens), 0),
                      COALESCE(SUM(output_tokens), 0)
               FROM prompts
               WHERE started_at >= ? AND NOT (prompt_id LIKE 'cph:%' AND status = 'open')
               GROUP BY m ORDER BY 3 DESC, m ASC""",
            (since,),
        ).fetchall()
        route_rows = conn.execute(
            """SELECT route_tier, COALESCE(route_strategy, 'default'), COUNT(*),
                      COALESCE(SUM(input_tokens + cache_read_tokens + cache_write_tokens), 0),
                      COALESCE(SUM(output_tokens), 0),
                      COALESCE(SUM(CASE WHEN route_escalated = 1 THEN 1 ELSE 0 END), 0)
               FROM prompts
               WHERE started_at >= ? AND NOT (prompt_id LIKE 'cph:%' AND status = 'open')
               GROUP BY route_tier, route_strategy""",
            (since,),
        ).fetchall()
        budgets = _read_telemetry_budgets(conn)
    except sqlite3.Error:
        conn.close()
        return _collect_telemetry_jsonl(days, mod_info)
    conn.close()

    out["available"] = True
    out["source"] = "sqlite"
    if summary:
        cread = int(summary[3] or 0)
        cin = int(summary[4] or 0)
        out["prompts"] = int(summary[0] or 0)
        out["tokens_used"] = int(summary[1] or 0)
        out["output_tokens"] = int(summary[2] or 0)
        out["cache_read_tokens"] = cread
        out["cache_input_total"] = cin
        out["cache_hit_pct"] = round(100.0 * cread / cin, 1) if cin else None
        out["ai_units"] = round(float(summary[5] or 0.0), 2)
        out["failed_turns"] = int(summary[6] or 0)
    out["latency_p50_ms"] = _percentile(latencies, 0.5)
    out["latency_p95_ms"] = _percentile(latencies, 0.95)
    if tool_row:
        t_all = int(tool_row[0] or 0)
        t_known = int(tool_row[1] or 0)
        t_fail = int(tool_row[2] or 0)
        out["tool_calls"] = t_all
        out["tool_known"] = t_known
        out["tool_failures"] = t_fail
        out["tool_failure_pct"] = round(100.0 * t_fail / t_known, 1) if t_known else None

    out["budgets"] = budgets
    out["daily"] = {
        str(d): {
            "prompts": int(cnt or 0),
            "tokens_used": int(tok or 0),
            "cache_hit_pct": round(100.0 * int(cr or 0) / int(ci or 0), 1) if int(ci or 0) else None,
        }
        for d, cnt, tok, cr, ci in daily_rows
        if d
    }
    out["repos"] = [
        {
            "repo": str(r),
            "prompts": int(cnt or 0),
            "tokens_used": int(tok or 0),
            "output_tokens": int(tout or 0),
            "ai_units": round(float(aiu or 0.0), 2),
        }
        for r, cnt, tok, tout, aiu in repo_rows
    ]
    out["models"] = [
        {
            "model": str(m),
            "prompts": int(cnt or 0),
            "tokens_used": int(tok or 0),
            "output_tokens": int(tout or 0),
        }
        for m, cnt, tok, tout in model_rows[:15]
    ]

    routed = unrouted = escalated = 0
    tiers_acc: dict[str, dict[str, int]] = {}
    strategies: dict[str, int] = {}
    for tier, strat, cnt, tin, tout, esc in route_rows:
        n = int(cnt or 0)
        if not tier:
            unrouted += n
            continue
        routed += n
        esc_n = int(esc or 0)
        escalated += esc_n
        t_ent = tiers_acc.setdefault(
            str(tier), {"prompts": 0, "input": 0, "output": 0, "escalated": 0}
        )
        t_ent["prompts"] += n
        t_ent["input"] += int(tin or 0)
        t_ent["output"] += int(tout or 0)
        t_ent["escalated"] += esc_n
        strategies[str(strat)] = strategies.get(str(strat), 0) + n
    out["router"] = _finalize_router_stats(routed, unrouted, escalated, tiers_acc, strategies)
    return out


def _collect_compact(days: int, mod_info: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "available": False,
        "installed": bool(mod_info.get("installed")),
        "enabled": bool(mod_info.get("enabled")),
        "preset": mod_info.get("preset", "balanced"),
        "guard_enabled": bool(mod_info.get("guard_enabled")),
        "guard_max_tokens": int(mod_info.get("guard_max_tokens", 2000)),
        "raw_failures": int(mod_info.get("raw_failures", 0)),
        "runs": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "tokens_saved": 0,
        "reduction_pct": None,
        "daily": {},
        "surfaces": {},
        "commands": [],
        "repos": {},
    }
    conn = _ro_connect(paths.compact_home() / "prompt-compact.db")
    if conn is None:
        return out
    cutoff = _local_day_cutoff_ts(days)
    try:
        tot = conn.execute(
            """SELECT COUNT(*), COALESCE(SUM(tokens_in), 0), COALESCE(SUM(tokens_out), 0)
               FROM events WHERE ts >= ?""",
            (cutoff,),
        ).fetchone()
        daily_rows = conn.execute(
            """SELECT date(ts, 'unixepoch', 'localtime') AS d,
                      COUNT(*), COALESCE(SUM(tokens_in), 0), COALESCE(SUM(tokens_out), 0)
               FROM events WHERE ts >= ? GROUP BY d ORDER BY d""",
            (cutoff,),
        ).fetchall()
        surf_rows = conn.execute(
            """SELECT surface, COUNT(*), COALESCE(SUM(tokens_in), 0), COALESCE(SUM(tokens_out), 0)
               FROM events WHERE ts >= ? GROUP BY surface ORDER BY 2 DESC, surface ASC""",
            (cutoff,),
        ).fetchall()
        cmd_rows = conn.execute(
            """SELECT command, COUNT(*), COALESCE(SUM(tokens_in), 0), COALESCE(SUM(tokens_out), 0)
               FROM events WHERE ts >= ?
               GROUP BY command ORDER BY (SUM(tokens_in) - SUM(tokens_out)) DESC, 2 DESC LIMIT 20""",
            (cutoff,),
        ).fetchall()
        repo_rows = conn.execute(
            """SELECT COALESCE(NULLIF(repo, ''), '(unknown)') AS r,
                      COUNT(*), COALESCE(SUM(tokens_in), 0), COALESCE(SUM(tokens_out), 0)
               FROM events WHERE ts >= ? GROUP BY r""",
            (cutoff,),
        ).fetchall()
    except sqlite3.Error:
        conn.close()
        return out
    conn.close()

    out["available"] = True
    if tot:
        tin, tout = int(tot[1] or 0), int(tot[2] or 0)
        saved = max(0, tin - tout)
        out["runs"] = int(tot[0] or 0)
        out["tokens_in"] = tin
        out["tokens_out"] = tout
        out["tokens_saved"] = saved
        out["reduction_pct"] = round(100.0 * saved / tin, 1) if tin > 0 else None

    out["daily"] = {
        str(d): {
            "runs": int(cnt or 0),
            "tokens_in": int(tin or 0),
            "tokens_saved": max(0, int(tin or 0) - int(tout or 0)),
        }
        for d, cnt, tin, tout in daily_rows
        if d
    }
    for surf, cnt, tin, tout in surf_rows:
        tin_i, tout_i = int(tin or 0), int(tout or 0)
        sv = max(0, tin_i - tout_i)
        out["surfaces"][str(surf)] = {
            "runs": int(cnt or 0),
            "tokens_in": tin_i,
            "tokens_saved": sv,
            "pct_saved": round(100.0 * sv / tin_i, 1) if tin_i > 0 else 0.0,
        }
    out["commands"] = [
        {
            "command": str(cmd),
            "runs": int(cnt or 0),
            "tokens_in": int(tin or 0),
            "tokens_saved": max(0, int(tin or 0) - int(tout or 0)),
            "pct_saved": round(100.0 * max(0, int(tin or 0) - int(tout or 0)) / int(tin or 0), 1)
            if int(tin or 0) > 0
            else 0.0,
        }
        for cmd, cnt, tin, tout in cmd_rows
    ]
    out["repos"] = {
        str(r): {
            "runs": int(cnt or 0),
            "tokens_in": int(tin or 0),
            "tokens_saved": max(0, int(tin or 0) - int(tout or 0)),
        }
        for r, cnt, tin, tout in repo_rows
    }
    return out


def _parse_markdown_template(path: Path, scope: str) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    lines = raw.replace("\r\n", "\n").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end_idx = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end_idx is None:
        return None
    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :]).strip()
    tid = path.stem
    title = tid
    tags: list[str] = []
    for line in fm_lines:
        if line.startswith((" ", "\t")) or ":" not in line:
            continue
        k, v = line.split(":", 1)
        key = k.strip().lower()
        val = v.strip().strip('"').strip("'")
        if key == "id" and val:
            tid = val
        elif key == "title" and val:
            title = val
        elif key == "tags" and val.startswith("[") and val.endswith("]"):
            tags = [p.strip().strip('"').strip("'") for p in val[1:-1].split(",") if p.strip()]
    est_tokens = max(1, math.ceil(len(body) / 4)) if body else 0
    return {"id": tid, "title": title, "scope": scope, "tags": tags, "tokens": est_tokens}


def _collect_library(mod_info: dict[str, Any], cwd: str | Path | None = None) -> dict[str, Any]:
    templates_by_id: dict[str, dict[str, Any]] = {}
    cli_bin = shutil.which("prompt-library")
    if cli_bin:
        try:
            proc = subprocess.run(
                [cli_bin, "list", "--json"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
                cwd=str(cwd) if cwd else None,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                parsed = json.loads(proc.stdout)
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict) and item.get("id"):
                            templates_by_id[str(item["id"])] = {
                                "id": str(item["id"]),
                                "title": str(item.get("title") or item["id"]),
                                "scope": str(item.get("scope") or "user"),
                                "tags": [str(t) for t in item.get("tags", []) if isinstance(t, str)],
                                "tokens": int(item.get("tokens") or 0),
                            }
        except (OSError, subprocess.SubprocessError, ValueError):
            pass

    if not templates_by_id:
        user_dir = paths.library_home() / "templates"
        if user_dir.is_dir():
            for md in sorted(user_dir.glob("*.md")):
                tpl = _parse_markdown_template(md, "user")
                if tpl:
                    templates_by_id[tpl["id"]] = tpl
        proj_dir = registry._find_project_library_dir(cwd)
        if proj_dir is not None:
            for md in sorted(proj_dir.glob("*.md")):
                tpl = _parse_markdown_template(md, "project")
                if tpl:
                    templates_by_id[tpl["id"]] = tpl

    scopes = {"project": 0, "user": 0, "builtin": 0}
    tag_counts: dict[str, int] = {}
    for tpl in templates_by_id.values():
        sc = tpl["scope"]
        scopes[sc] = scopes.get(sc, 0) + 1
        for tag in tpl["tags"]:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1

    top_tags = [
        {"tag": k, "count": v}
        for k, v in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:12]
    ]
    return {
        "installed": bool(mod_info.get("installed")),
        "prefix": mod_info.get("prefix", "pl-"),
        "include_builtins": bool(mod_info.get("include_builtins", True)),
        "total_templates": len(templates_by_id),
        "scopes": scopes,
        "synced_total": int(mod_info.get("synced_total", 0)),
        "claude_synced": int(mod_info.get("claude_synced", 0)),
        "copilot_synced": int(mod_info.get("copilot_synced", 0)),
        "missing_synced": int(mod_info.get("missing_synced", 0)),
        "top_tags": top_tags,
        "templates": sorted(templates_by_id.values(), key=lambda t: (t["scope"], t["id"]))[:40],
    }


def _merge_repos(
    tel_repos: list[dict[str, Any]], cmp_repos: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for r in tel_repos:
        name = r["repo"]
        merged[name] = {
            "repo": name,
            "prompts": r["prompts"],
            "tokens_used": r["tokens_used"],
            "output_tokens": r["output_tokens"],
            "ai_units": r["ai_units"],
            "compact_runs": 0,
            "tokens_saved": 0,
            "reduction_pct": None,
        }
    for name, c in cmp_repos.items():
        entry = merged.setdefault(
            name,
            {
                "repo": name,
                "prompts": 0,
                "tokens_used": 0,
                "output_tokens": 0,
                "ai_units": 0.0,
                "compact_runs": 0,
                "tokens_saved": 0,
                "reduction_pct": None,
            },
        )
        entry["compact_runs"] = c["runs"]
        entry["tokens_saved"] = c["tokens_saved"]
        denom = entry["tokens_used"] + c["tokens_saved"]
        entry["reduction_pct"] = round(100.0 * c["tokens_saved"] / denom, 1) if denom > 0 else None

    return sorted(
        merged.values(),
        key=lambda x: (-(x["tokens_used"] + x["tokens_saved"]), x["repo"]),
    )


def _collect_shield(days: int, mod_info: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "available": False,
        "installed": bool(mod_info.get("installed")),
        "enabled": bool(mod_info.get("enabled")),
        "preset": mod_info.get("preset", "balanced"),
        "tool_action": mod_info.get("tool_action", "ask"),
        "fail_closed": bool(mod_info.get("fail_closed")),
        "events": 0,
        "by_action": {"block": 0, "ask": 0, "deny": 0, "override": 0},
        "by_category": {},
        "top_rules": [],
    }
    events_file = paths.shield_home() / "events.jsonl"
    if not events_file.is_file():
        return out
    try:
        raw = events_file.read_text(encoding="utf-8")
    except OSError:
        return out
    out["available"] = True
    cutoff = datetime.fromtimestamp(_local_day_cutoff_ts(days), tz=timezone.utc)
    by_action: dict[str, int] = {"block": 0, "ask": 0, "deny": 0, "override": 0}
    by_cat: dict[str, int] = {}
    rule_counts: dict[str, dict[str, Any]] = {}
    total = 0
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        ts_str = ev.get("ts")
        if not isinstance(ts_str, str):
            continue
        try:
            dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt < cutoff:
            continue
        total += 1
        act = str(ev.get("action") or "unknown")
        by_action[act] = by_action.get(act, 0) + 1
        cat = str(ev.get("category") or "unknown")
        by_cat[cat] = by_cat.get(cat, 0) + 1
        rid = str(ev.get("rule_id") or "unknown")
        ent = rule_counts.setdefault(
            rid,
            {
                "rule_id": rid,
                "count": 0,
                "category": cat,
                "severity": str(ev.get("severity") or "medium"),
            },
        )
        ent["count"] += 1

    out["events"] = total
    out["by_action"] = by_action
    out["by_category"] = by_cat
    out["top_rules"] = sorted(rule_counts.values(), key=lambda x: (-x["count"], x["rule_id"]))[:8]
    return out


def _collect_estimate(days: int, mod_info: dict[str, Any]) -> dict[str, Any]:
    """Summarize Prompt Estimate predictions vs actuals (numbers only, read-only)."""
    out: dict[str, Any] = {
        "available": False,
        "installed": bool(mod_info.get("installed")),
        "enabled": bool(mod_info.get("enabled")),
        "preset": mod_info.get("preset", "balanced"),
        "advisory": mod_info.get("advisory", "warn"),
        "estimates": 0,
        "completed": 0,
        "warned": 0,
        "avg_turn_tokens": None,
        "mean_abs_err_pct": None,
        "by_task": {},
    }
    db_file = paths.estimate_home() / "prompt-estimate.db"
    if not db_file.is_file():
        return out
    cutoff = datetime.fromtimestamp(_local_day_cutoff_ts(days), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        conn = sqlite3.connect(f"{db_file.resolve().as_uri()}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return out
    try:
        head = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(warned), 0), AVG(pred_turn) FROM estimates WHERE ts >= ?",
            (cutoff,),
        ).fetchone()
        done = conn.execute(
            "SELECT COUNT(*), AVG(ABS(err_pct)) FROM estimates WHERE status = 'done' AND ts >= ?",
            (cutoff,),
        ).fetchone()
        tasks = conn.execute(
            "SELECT task, COUNT(*) FROM estimates WHERE ts >= ? GROUP BY task ORDER BY COUNT(*) DESC, task",
            (cutoff,),
        ).fetchall()
    except sqlite3.Error:
        return out
    finally:
        conn.close()
    out["available"] = True
    out["estimates"] = int(head[0])
    out["warned"] = int(head[1])
    out["avg_turn_tokens"] = round(head[2]) if head[2] is not None else None
    out["completed"] = int(done[0])
    out["mean_abs_err_pct"] = round(done[1], 1) if done[1] is not None else None
    out["by_task"] = {str(t): int(n) for t, n in tasks}
    return out


def collect_window_data(
    days: int,
    *,
    tools: dict[str, dict[str, Any]] | None = None,
    cwd: str | Path | None = None,
) -> dict[str, Any]:
    """Collect read-only Telemetry, Compact, Router, Shield, and Estimate metrics for the last `days` local days."""
    if days < 1 or days > 365:
        raise ValueError("days must be between 1 and 365")
    tool_map = tools if tools is not None else registry.inspect_all(cwd=cwd)
    tel = _collect_telemetry(days, tool_map["telemetry"])
    cmp_data = _collect_compact(days, tool_map["compact"])
    sh_data = _collect_shield(days, tool_map["shield"])
    est_data = _collect_estimate(days, tool_map["estimate"])

    axis = _date_axis(days)
    daily: list[dict[str, Any]] = []
    for day in axis:
        t_day = tel["daily"].get(day, {})
        c_day = cmp_data["daily"].get(day, {})
        daily.append(
            {
                "day": day,
                "tokens_used": int(t_day.get("tokens_used", 0)),
                "tokens_saved": int(c_day.get("tokens_saved", 0)),
                "prompts": int(t_day.get("prompts", 0)),
                "compact_runs": int(c_day.get("runs", 0)),
            }
        )

    repos = _merge_repos(tel["repos"], cmp_data["repos"])
    used = tel["tokens_used"]
    saved = cmp_data["tokens_saved"]
    denom = used + saved
    active_count = sum(1 for t in tool_map.values() if t.get("installed"))

    kpis = {
        "tokens_used": used,
        "tokens_saved": saved,
        "effective_reduction_pct": round(100.0 * saved / denom, 1) if denom > 0 else None,
        "cache_hit_pct": tel["cache_hit_pct"],
        "prompts": tel["prompts"],
        "compact_runs": cmp_data["runs"],
        "shield_events": sh_data["events"],
        "estimates": est_data["estimates"],
        "routed_pct": tel["router"]["routed_pct"],
        "active_tools": active_count,
        "total_tools": len(registry.ALL_TOOLS),
    }
    return {
        "days": days,
        "kpis": kpis,
        "daily": daily,
        "repos": repos,
        "telemetry": tel,
        "compact": cmp_data,
        "router": {**tel["router"], "host": tool_map["router"]},
        "shield": sh_data,
        "estimate": est_data,
    }


def collect_dashboard_payload(
    days: int = 7,
    *,
    include_windows: tuple[int, ...] = (7, 14, 30, 90),
    cwd: str | Path | None = None,
) -> dict[str, Any]:
    """Collect the complete cross-tool payload across standard windows for static or live dashboards."""
    if days < 1 or days > 365:
        raise ValueError("days must be between 1 and 365")
    work_dir = cwd or os.getcwd()
    tool_map = registry.inspect_all(cwd=work_dir)
    lib = _collect_library(tool_map["library"], cwd=work_dir)
    window_days = sorted({*include_windows, days})
    windows = {
        str(w): collect_window_data(w, tools=tool_map, cwd=work_dir) for w in window_days
    }
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "suite_version": __version__,
        "default_days": days,
        "tools": tool_map,
        "router_status": tool_map["router"],
        "library": lib,
        "windows": windows,
    }
