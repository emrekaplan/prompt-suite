"""Small, read-only MCP server for local prompt telemetry."""

import json
import sys

from . import db

MAX_ROWS = 200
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


def _limit(value, default=MAX_ROWS):
    try:
        return max(1, min(MAX_ROWS, int(value)))
    except (TypeError, ValueError):
        return default


def _rows(conn, sql, params=()):
    cur = conn.execute(sql, params)
    names = [col[0] for col in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchmany(MAX_ROWS)]


def call_tool(conn, name, arguments=None):
    arguments = arguments or {}
    if name == "daily_spend":
        days = _limit(arguments.get("days"), 30)
        return _rows(
            conn,
            """SELECT date(started_at) AS day, COUNT(*) AS prompts,
                      COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens +
                                   cache_write_tokens), 0) AS tokens,
                      ROUND(SUM(cost_usd), 6) AS cost_usd
               FROM prompts
               WHERE started_at >= datetime('now', ?)
               GROUP BY day ORDER BY day DESC""",
            (f"-{days} days",),
        )
    if name == "turn_summary":
        limit = _limit(arguments.get("limit"))
        preview = bool(arguments.get("include_preview"))
        selected = "p.prompt_preview," if preview else ""
        return _rows(
            conn,
            f"""SELECT p.prompt_id, p.started_at, p.client, p.status, p.model,
                       p.input_tokens, p.output_tokens, p.cache_read_tokens,
                       p.cache_write_tokens, p.cost_usd, p.latency_ms,
                       {selected} p.llm_call_count, p.tool_call_count,
                       p.feedback_score, p.feedback_note
                FROM prompts p ORDER BY p.started_at DESC LIMIT ?""",
            (limit,),
        )
    if name == "tool_stats":
        return _rows(
            conn,
            """SELECT p.client, COUNT(*) AS tool_calls, COUNT(DISTINCT p.prompt_id) AS prompts
               FROM tool_calls t JOIN prompts p ON p.prompt_id=t.prompt_id
               GROUP BY p.client ORDER BY tool_calls DESC""",
        )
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
    raise ValueError(f"unknown tool: {name}")


def _response(request_id, result=None, error=None):
    response = {"jsonrpc": "2.0", "id": request_id}
    response["error" if error else "result"] = error or result
    return response


def handle(request, conn):
    method = request.get("method")
    request_id = request.get("id")
    if method == "initialize":
        return _response(
            request_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "prompt_telemetry", "version": "1.0.0"},
            },
        )
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return _response(request_id, {"tools": TOOLS})
    if method == "tools/call":
        params = request.get("params") or {}
        try:
            value = call_tool(conn, params.get("name"), params.get("arguments"))
            return _response(
                request_id,
                {"content": [{"type": "text", "text": json.dumps(value, default=str)}]},
            )
        except (ValueError, KeyError) as exc:
            return _response(request_id, error={"code": -32602, "message": str(exc)})
    return _response(request_id, error={"code": -32601, "message": "method not found"})


def serve(stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    conn = db.connect()
    try:
        for line in stdin:
            try:
                request = json.loads(line)
                response = handle(request, conn)
                if response is not None:
                    stdout.write(json.dumps(response) + "\n")
                    stdout.flush()
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                stdout.write(json.dumps(_response(None, error={"code": -32700, "message": str(exc)})) + "\n")
                stdout.flush()
    finally:
        conn.close()


if __name__ == "__main__":
    serve()
