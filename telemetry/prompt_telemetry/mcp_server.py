"""Small stdio MCP server for local prompt telemetry: read-only queries plus record_feedback."""

import json
import sqlite3
import sys
import time

from . import db, insights

MAX_ROWS = 200
SYNC_INTERVAL_S = 5.0
SYNC_BUDGET_S = 1.0
_last_sync = 0.0
PROTOCOL_VERSION = "2024-11-05"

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


def _limit(value, default=MAX_ROWS):
    try:
        return max(1, min(MAX_ROWS, int(value)))
    except (TypeError, ValueError):
        return default


def _sync(conn):
    """Import new Copilot telemetry before answering, at most every few seconds."""
    global _last_sync
    if time.monotonic() - _last_sync < SYNC_INTERVAL_S:
        return
    _last_sync = time.monotonic()
    try:
        from . import copilot
        copilot.import_all(conn, retention=True, budget_s=SYNC_BUDGET_S)
    except Exception as exc:  # noqa: BLE001 - stale data beats a failed query
        db.log_error(f"mcp import: {exc!r}")


def _rows(conn, sql, params=()):
    cur = conn.execute(sql, params)
    names = [col[0] for col in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchmany(MAX_ROWS)]


def call_tool(conn, name, arguments=None):
    arguments = arguments or {}
    if name in ("daily_spend", "turn_summary", "tool_stats", "waste_report", "anomaly_alerts"):
        _sync(conn)
    if name == "daily_spend":
        days = _limit(arguments.get("days"), 30)
        # Same day boundaries and filters as `prompt_telemetry stats`.
        return _rows(
            conn,
            """SELECT date(started_at, 'localtime') AS day, COUNT(*) AS prompts,
                      COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens +
                                   cache_write_tokens), 0) AS tokens,
                      ROUND(SUM(cost_usd), 6) AS cost_usd,
                      COALESCE(SUM(cost_incomplete), 0) AS prompts_with_unpriced_calls
               FROM prompts
               WHERE started_at >= ? AND prompt_id NOT LIKE 'cph:%'
               GROUP BY day ORDER BY day DESC""",
            (db.add_seconds(db.now_iso(), -days * 86400),),
        )
    if name == "turn_summary":
        limit = _limit(arguments.get("limit"))
        preview = bool(arguments.get("include_preview"))
        selected = "p.prompt_preview," if preview else ""
        return _rows(
            conn,
            f"""SELECT p.prompt_id, p.started_at, p.client, p.status, p.model,
                       p.input_tokens, p.output_tokens, p.cache_read_tokens,
                       p.cache_write_tokens, p.cost_usd, p.cost_incomplete, p.latency_ms,
                       {selected} p.llm_call_count, p.tool_call_count,
                       p.feedback_score, p.feedback_note
                FROM prompts p WHERE p.prompt_id NOT LIKE 'cph:%'
                ORDER BY p.started_at DESC LIMIT ?""",
            (limit,),
        )
    if name == "tool_stats":
        return _rows(
            conn,
            """SELECT p.client, COUNT(*) AS tool_calls, COUNT(DISTINCT p.prompt_id) AS prompts
               FROM tool_calls t JOIN prompts p ON p.prompt_id=t.prompt_id
               GROUP BY p.client ORDER BY tool_calls DESC""",
        )
    if name == "waste_report":
        return insights.find_waste(conn, _limit(arguments.get("days"), 7), _limit(arguments.get("limit"), 20))
    if name == "anomaly_alerts":
        try:
            factor = float(arguments.get("factor", 3.0))
        except (TypeError, ValueError):
            raise ValueError("factor must be a number greater than 1") from None
        if factor <= 1:
            raise ValueError("factor must be a number greater than 1")
        try:
            baseline = max(1, min(365, int(arguments.get("baseline_days", 30))))
        except (TypeError, ValueError):
            raise ValueError("baseline_days must be an integer") from None
        return insights.find_anomalies(conn, _limit(arguments.get("days"), 1), baseline, factor)
    if name == "record_feedback":
        prompt_id = arguments.get("prompt_id")
        try:
            score = int(arguments["score"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("score must be an integer from 1 to 5")
        if not prompt_id or not 1 <= score <= 5:
            raise ValueError("prompt_id is required and score must be from 1 to 5")
        note = arguments.get("note")
        if note is not None and not isinstance(note, str):
            raise ValueError("note must be a string")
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
        return _response(
            request_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "prompt_telemetry", "version": "1.0.0"},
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
