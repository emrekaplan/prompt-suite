"""Small stdio MCP server for local prompt telemetry: read-only queries plus record_feedback."""

import json
import math
import sqlite3
import sys
import time

from . import __version__, db, insights

MAX_ROWS = 200
SYNC_INTERVAL_S = 5.0
SYNC_BUDGET_S = 1.0
SYNC_MAX_BYTES = db.MAX_JSONL_LINE_BYTES
_last_sync = 0.0
# Newest first. The server only uses tools with text content, which all of these versions support.
SUPPORTED_PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[0]

TOOLS = [
    {
        "name": "daily_spend",
        "description": "Summarize prompts, tokens, and estimated spend by day.",
        "inputSchema": {
            "type": "object",
            "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 200}},
        },
    },
    {
        "name": "turn_summary",
        "description": "List recent telemetry turns. Prompt previews are opt-in.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_ROWS},
                "include_preview": {"type": "boolean"},
            },
        },
    },
    {
        "name": "tool_stats",
        "description": "Summarize recorded tool calls by client.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "waste_report",
        "description": "Find prompts with avoidable cache rebuilds or write-heavy caching, with estimated cost.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "minimum": 1, "maximum": 200},
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_ROWS},
            },
        },
    },
    {
        "name": "anomaly_alerts",
        "description": "Flag recent prompts whose cost or tool/model-call counts far exceed the user's own p95.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "minimum": 1, "maximum": 200},
                "baseline_days": {"type": "integer", "minimum": 1, "maximum": 365},
                "factor": {"type": "number", "exclusiveMinimum": 1},
            },
        },
    },
    {
        "name": "routing_savings",
        "description": "Measured cost per Prompt Router strategy and tier against the same tokens at a "
                       "baseline model's prices.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "minimum": 1, "maximum": 200},
                "baseline": {"type": "string", "maxLength": 100},
            },
        },
    },
    {
        "name": "model_fit",
        "description": "Small Claude Code turns run on a pricier model, re-priced at cheaper models (an estimate).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "minimum": 1, "maximum": 200},
                "max_output": {"type": "integer", "minimum": 1, "maximum": 100000},
                "max_tools": {"type": "integer", "minimum": 0, "maximum": 100},
            },
        },
    },
    {
        "name": "pr_summary",
        "description": "AI usage recorded on a repository branch (counts, tokens, models, estimated cost) as "
                       "data plus Markdown for a pull request description and a git trailer line.",
        "inputSchema": {
            "type": "object",
            "required": ["repo", "branch"],
            "properties": {
                "repo": {"type": "string", "maxLength": 200},
                "branch": {"type": "string", "maxLength": 200},
                "days": {"type": "integer", "minimum": 1, "maximum": 365},
            },
        },
    },
    {
        "name": "record_feedback",
        "description": "Record a 1-5 rating for a telemetry turn.",
        "inputSchema": {
            "type": "object",
            "required": ["prompt_id", "score"],
            "properties": {
                "prompt_id": {"type": "string"},
                "score": {"type": "integer", "minimum": 1, "maximum": 5},
                "note": {"type": "string", "maxLength": 1000},
            },
        },
    },
]


class UnknownTool(ValueError):
    """Raised for a tool name the server does not offer (a protocol-level error)."""


def _integer_arg(arguments, name, default, minimum, maximum):
    value = arguments.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _factor_arg(arguments):
    value = arguments.get("factor", 3.0)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("factor must be a finite number greater than 1")
    try:
        value = float(value)
    except OverflowError:
        raise ValueError("factor must be a finite number greater than 1") from None
    if not math.isfinite(value) or value <= 1:
        raise ValueError("factor must be a finite number greater than 1")
    return value


def _sync(conn):
    """Import new Copilot telemetry before answering, at most every few seconds.

    Read-only: never truncates export files (that is left to the CLI)."""
    global _last_sync
    if time.monotonic() - _last_sync < SYNC_INTERVAL_S:
        return
    _last_sync = time.monotonic()
    try:
        from . import copilot
        copilot.import_all(conn, retention=False, max_bytes=SYNC_MAX_BYTES, budget_s=SYNC_BUDGET_S)
    except Exception as exc:  # noqa: BLE001 - stale data beats a failed query
        db.log_error(f"mcp import: {exc!r}")


def _rows(conn, sql, params=()):
    cur = conn.execute(sql, params)
    names = [col[0] for col in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchmany(MAX_ROWS)]


def call_tool(conn, name, arguments=None):
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ValueError("arguments must be an object")
    if name == "daily_spend":
        days = _integer_arg(arguments, "days", 30, 1, 200)
        _sync(conn)
        # Same day boundaries and filters as `prompt_telemetry stats`.
        return _rows(
            conn,
            """SELECT date(started_at, 'localtime') AS day, COUNT(*) AS prompts,
                      COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens +
                                   cache_write_tokens), 0) AS tokens,
                      ROUND(SUM(cost_usd), 6) AS cost_usd,
                      ROUND(SUM(ai_units), 6) AS ai_units,
                      COALESCE(SUM(cost_incomplete), 0) AS prompts_with_unpriced_calls
               FROM prompts
               WHERE started_at >= ? AND prompt_id NOT LIKE 'cph:%'
               GROUP BY day ORDER BY day DESC""",
            (db.local_day_start(days),),
        )
    if name == "turn_summary":
        limit = _integer_arg(arguments, "limit", MAX_ROWS, 1, MAX_ROWS)
        preview = arguments.get("include_preview", False)
        if not isinstance(preview, bool):
            raise ValueError("include_preview must be a boolean")
        _sync(conn)
        selected = "p.prompt_preview," if preview else ""
        return _rows(
            conn,
            f"""SELECT p.prompt_id, p.started_at, p.client, p.status, p.model,
                       p.input_tokens, p.output_tokens, p.cache_read_tokens,
                       p.cache_write_tokens, p.cost_usd, p.cost_incomplete, p.latency_ms,
                       {selected} p.llm_call_count, p.tool_call_count,
                       p.feedback_score, p.feedback_note, p.route_strategy, p.route_tier,
                       p.route_effort, p.route_escalated
                FROM prompts p WHERE p.prompt_id NOT LIKE 'cph:%'
                ORDER BY p.started_at DESC LIMIT ?""",
            (limit,),
        )
    if name == "tool_stats":
        _sync(conn)
        return _rows(
            conn,
            """SELECT p.client, COUNT(*) AS tool_calls, COUNT(DISTINCT p.prompt_id) AS prompts
               FROM tool_calls t JOIN prompts p ON p.prompt_id=t.prompt_id
               GROUP BY p.client ORDER BY tool_calls DESC""",
        )
    if name == "waste_report":
        days = _integer_arg(arguments, "days", 7, 1, 200)
        limit = _integer_arg(arguments, "limit", 20, 1, MAX_ROWS)
        _sync(conn)
        return insights.find_waste(conn, days, limit)
    if name == "anomaly_alerts":
        days = _integer_arg(arguments, "days", 1, 1, 200)
        baseline = _integer_arg(arguments, "baseline_days", 30, 1, 365)
        factor = _factor_arg(arguments)
        _sync(conn)
        return insights.find_anomalies(conn, days, baseline, factor)
    if name == "routing_savings":
        days = _integer_arg(arguments, "days", 7, 1, 200)
        baseline = arguments.get("baseline") or insights.baseline_model()
        if not isinstance(baseline, str) or not baseline or len(baseline) > 100:
            raise ValueError("baseline must be a model id")
        _sync(conn)
        return insights.routing_savings(conn, days, baseline)
    if name == "model_fit":
        days = _integer_arg(arguments, "days", 30, 1, 200)
        max_output = _integer_arg(arguments, "max_output", insights.FIT_MAX_OUTPUT, 1, 100000)
        max_tools = _integer_arg(arguments, "max_tools", insights.FIT_MAX_TOOLS, 0, 100)
        _sync(conn)
        return insights.model_fit(conn, days, max_output, max_tools)
    if name == "pr_summary":
        repo, branch = arguments.get("repo"), arguments.get("branch")
        if not all(isinstance(v, str) and 0 < len(v) <= 200 for v in (repo, branch)):
            raise ValueError("repo and branch must be non-empty strings")
        days = _integer_arg(arguments, "days", 0, 0, 365) or None
        _sync(conn)
        data = insights.pr_usage(conn, repo, branch, days)
        return {**data, "markdown": insights.pr_markdown(data), "trailer": insights.pr_trailer(data)}
    if name == "record_feedback":
        prompt_id = arguments.get("prompt_id")
        score = arguments.get("score")
        if isinstance(score, bool) or not isinstance(score, int):
            raise ValueError("score must be an integer from 1 to 5")
        if not isinstance(prompt_id, str) or not prompt_id or not 1 <= score <= 5:
            raise ValueError("prompt_id is required and score must be from 1 to 5")
        note = arguments.get("note")
        if note is not None and not isinstance(note, str):
            raise ValueError("note must be a string")
        if note is not None and len(note) > 1000:
            raise ValueError("note must be at most 1000 characters")
        cur = conn.execute(
            "UPDATE prompts SET feedback_score=?, feedback_note=? WHERE prompt_id=?",
            (score, note, prompt_id),
        )
        if cur.rowcount != 1:
            raise ValueError("prompt_id was not found")
        if conn.isolation_level is not None:
            conn.commit()
        return {"prompt_id": prompt_id, "score": score, "note": note}
    raise UnknownTool(f"unknown tool: {name}")


def _response(request_id, result=None, error=None):
    response = {"jsonrpc": "2.0", "id": request_id}
    response["error" if error else "result"] = error or result
    return response


def _error(request_id, code, message):
    return _response(request_id, error={"code": code, "message": message})


def handle(request, conn):
    if not isinstance(request, dict):
        return _error(None, -32600, "invalid request")
    method = request.get("method")
    if "id" not in request:
        return None  # notifications never get a response
    request_id = request["id"]
    if not isinstance(method, str):
        return _error(request_id, -32600, "invalid request")
    if method == "initialize":
        params = request.get("params")
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        # Echo a version we support; otherwise offer our latest and let the client decide.
        version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
        return _response(
            request_id,
            {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "prompt_telemetry", "version": __version__},
            },
        )
    if method == "ping":
        return _response(request_id, {})
    if method == "tools/list":
        return _response(request_id, {"tools": TOOLS})
    if method == "tools/call":
        params = request.get("params")
        if not isinstance(params, dict):
            return _error(request_id, -32602, "params must be an object")
        arguments = params.get("arguments")
        if arguments is not None and not isinstance(arguments, dict):
            return _error(request_id, -32602, "arguments must be an object")
        try:
            value = call_tool(conn, params.get("name"), arguments)
            return _response(
                request_id,
                {"content": [{"type": "text", "text": json.dumps(value, default=str)}]},
            )
        except UnknownTool as exc:
            return _error(request_id, -32602, str(exc))
        except (ValueError, KeyError, sqlite3.Error) as exc:
            # Execution errors go back as tool results so the model can read and correct them.
            return _response(
                request_id,
                {"content": [{"type": "text", "text": str(exc)}], "isError": True},
            )
    return _error(request_id, -32601, "method not found")


def _write(stdout, message):
    stdout.write(json.dumps(message) + "\n")
    stdout.flush()


def serve(stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    conn = db.connect()
    try:
        for line in stdin:
            if not line.strip():
                continue
            try:
                request = json.loads(line)
            except ValueError as exc:
                _write(stdout, _error(None, -32700, str(exc)))
                continue
            try:
                response = handle(request, conn)
            except Exception as exc:  # noqa: BLE001 - one bad request must not end the server
                db.log_error(f"mcp: {exc!r}")
                request_id = request.get("id") if isinstance(request, dict) else None
                response = _error(request_id, -32603, "internal error")
            if response is not None:
                _write(stdout, response)
    finally:
        conn.close()


if __name__ == "__main__":
    serve()
