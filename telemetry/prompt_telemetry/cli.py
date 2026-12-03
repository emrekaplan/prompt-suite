import json
import math
import sys

CLAUDE_HOOKS = {
    "hooks": {
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "prompt_telemetry", "args": ["hook", "claude"], "timeout": 5}]}],
        "Stop": [{"hooks": [{"type": "command", "command": "prompt_telemetry", "args": ["hook", "claude"], "async": True}]}],
        "SubagentStop": [{"matcher": "*", "hooks": [{"type": "command", "command": "prompt_telemetry", "args": ["hook", "claude"], "async": True}]}],
        "SessionEnd": [{"matcher": "*", "hooks": [{"type": "command", "command": "prompt_telemetry", "args": ["hook", "claude"], "timeout": 2}]}],
    }
}

COPILOT_HOOKS = {
    "version": 1,
    "hooks": {
        # Pass the event name: camelCase payloads carry none, so it would otherwise be inferred.
        ev: [{"type": "command", "exec": "prompt_telemetry", "args": ["hook", "copilot", ev], "timeoutSec": 5}]
        for ev in ("userPromptSubmitted", "agentStop", "sessionEnd")
    },
}


def _init(args):
    from . import db
    conn = db.connect()
    db.init_db(conn)
    db.ensure_dirs()
    db.secure_files()
    conn.close()
    print(f"Database ready: {db.db_path()} (WAL, mode 0600)")
    both = not (args.claude or args.copilot)
    if args.claude or both:
        print("\n# Claude Code: merge into ~/.claude/settings.json (user level, not the repo's)")
        print(json.dumps(CLAUDE_HOOKS, indent=2))
    if args.copilot or both:
        otel = db.otel_dir()
        print("\n# Copilot CLI: add to your shell profile (prompt_telemetry never edits it)")
        print(f"export COPILOT_OTEL_FILE_EXPORTER_PATH={otel}/copilot-cli.jsonl")
        print("# Leave COPILOT_OTEL_CAPTURE_CONTENT unset/off.")
        print("\n# VS Code Copilot Chat: settings.json")
        print(json.dumps({
            "github.copilot.chat.otel.enabled": True,
            "github.copilot.chat.otel.exporterType": "file",
            "github.copilot.chat.otel.outfile": f"{otel}/vscode.jsonl"}, indent=2))
        print("\n# Optional Copilot CLI hooks (prompt preview + import trigger): ~/.copilot/hooks/prompt_telemetry.json")
        print(json.dumps(COPILOT_HOOKS, indent=2))


def _positive_int(value):
    value = int(value)
    if value < 1:
        raise ValueError("must be at least 1")
    return value


def _factor(value):
    value = float(value)
    if not math.isfinite(value) or value <= 1:
        raise ValueError("must be a finite number greater than 1")
    return value


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "mcp":
        from .mcp_server import serve
        serve()
        return 0
    if argv and argv[0] == "hook":
        from .hook import run
        return run(argv[1:])

    import argparse
    ap = argparse.ArgumentParser(prog="prompt_telemetry", description="Per-prompt telemetry for Claude Code and Copilot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="create the DB and print config snippets")
    p.add_argument("--claude", action="store_true")
    p.add_argument("--copilot", action="store_true")
    p = sub.add_parser("hook", help="hook entry point (reads stdin JSON)")
    p.add_argument("client", choices=["claude", "copilot"])
    p = sub.add_parser("import", help="import new telemetry")
    p.add_argument("source", choices=["copilot"])
    p.add_argument("file", nargs="?")
    p = sub.add_parser("stats", help="totals")
    p.add_argument("--days", type=_positive_int, default=7)
    p.add_argument("--by", choices=["day", "repo", "model", "client"], default="day")
    p = sub.add_parser("tail", help="last N prompts")
    p.add_argument("-n", type=_positive_int, default=20)
    p = sub.add_parser("dashboard", help="generate a local HTML usage dashboard")
    p.add_argument("--days", type=_positive_int, default=7)
    p.add_argument("-o", "--output", help="output HTML path (default: dashboard.html in the data directory)")
    p = sub.add_parser("waste", help="find avoidable cache rebuilds and write-heavy prompts")
    p.add_argument("--days", type=_positive_int, default=7)
    p.add_argument("--limit", type=_positive_int, default=20)
    p.add_argument("--json", action="store_true", help="print JSON instead of a table")
    p = sub.add_parser("alerts", help="flag prompts far above your own cost / tool-call baseline")
    p.add_argument("--days", type=_positive_int, default=1)
    p.add_argument("--baseline-days", type=_positive_int, default=30)
    p.add_argument("--factor", type=_factor, default=3.0, help="alert above FACTOR x baseline p95 (default 3)")
    p.add_argument("--json", action="store_true", help="print JSON instead of a table")
    p.add_argument("--exit-code", action="store_true", help="exit 1 when any alert fires (for scripts)")
    p = sub.add_parser("rescan", help="reset offsets and re-parse")
    p.add_argument("--all", action="store_true", required=True)
    sub.add_parser("doctor", help="check the setup")
    args = ap.parse_args(argv)

    from . import db, report
    if args.cmd == "init":
        _init(args)
        return 0
    if args.cmd == "doctor":
        report.doctor(db.connect)
        return 0
    conn = db.connect()
    status = 0
    try:
        if args.cmd == "import":
            from . import copilot
            n = copilot.import_all(conn, [args.file] if args.file else None, retention=True)
            print(f"imported {n} new lines")
        elif args.cmd == "stats":
            report.stats(conn, args.days, args.by)
        elif args.cmd == "tail":
            report.tail(conn, args.n)
        elif args.cmd == "dashboard":
            print(f"Dashboard written: {report.dashboard(conn, args.days, args.output)}")
        elif args.cmd == "waste":
            report.waste(conn, args.days, args.limit, args.json)
        elif args.cmd == "alerts":
            found = report.alerts(conn, args.days, args.baseline_days, args.factor, args.json)
            status = 1 if (args.exit_code and found["alerts"]) else 0
        elif args.cmd == "rescan":
            report.rescan(conn)
            print("rescan complete")
    finally:
        conn.close()
    return status


if __name__ == "__main__":
    sys.exit(main())
