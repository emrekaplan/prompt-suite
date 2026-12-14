#!/usr/bin/env python3
"""Merge per-check evidence into one bundle, verify it is complete, write evidence.json + summary.md.

Fail-closed: a missing, duplicated, unreadable or non-PASS expected check makes the bundle FAIL (exit 1).
The SHA-256 digest fingerprints the canonical bundle and detects partial/accidental edits. It is NOT a
signature: anyone able to rewrite the artifact can recompute it. Use artifact attestations (D6) for that.
Verify: remove "evidence_digest_sha256", dump with sort_keys=True, separators=(",", ":"),
ensure_ascii=False, then hash with SHA-256.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

MARKER = "<!-- ai-pr-gate-evidence -->"


def load_records(root: Path, problems: list[str]) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for path in sorted(root.rglob("check-*.json")):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            name = str(rec["name"])
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
            problems.append(f"unreadable evidence file {path.name}: {exc}")
            continue
        if name in records:
            problems.append(f"duplicate evidence for '{name}'")
        records[name] = rec
    return records


def cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_summary(bundle: dict[str, Any]) -> str:
    ok = bundle["overall_status"] == "PASS"
    run = f" · [workflow run]({bundle['run_url']})" if bundle["run_url"] else ""
    lines = [
        MARKER,
        f"## AI PR Gate: {'✅ PASS' if ok else '❌ FAIL'}",
        f"- Commit `{bundle['head_sha'][:12]}` vs base `{bundle['base_sha'][:12]}`{run}",
        f"- Evidence digest (SHA-256): `{bundle['evidence_digest_sha256']}`",
        "",
        "| Check | Status | Duration | Metrics |",
        "| :--- | :---: | ---: | :--- |",
    ]
    for rec in bundle["checks"]:
        metrics = ", ".join(f"{k}={v}" for k, v in sorted(rec.get("metrics", {}).items())) or "-"
        status = "PASS" if rec.get("status") == "PASS" else f"**FAIL** (exit {rec.get('exit_code')})"
        lines.append(f"| `{cell(rec['name'])}` | {status} | {rec.get('duration_sec', 0)}s | {cell(metrics)} |")
    if bundle["problems"]:
        lines += ["", "### Problems", *[f"- {cell(p)}" for p in bundle["problems"]]]
    for rec in bundle["checks"]:
        if rec.get("status") != "PASS":
            tail = str(rec.get("output_tail", "")).replace("~~~", "~ ~ ~")[-1500:]
            lines += ["", f"<details><summary>{cell(rec['name'])}: last output lines</summary>", "",
                      "~~~text", tail, "~~~", "</details>"]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True, type=Path)
    parser.add_argument("--expected", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    problems: list[str] = []
    try:
        expected = [ln.strip() for ln in args.expected.read_text(encoding="utf-8").splitlines()
                    if ln.strip() and not ln.lstrip().startswith("#")]
    except OSError as exc:
        expected = []
        problems.append(f"cannot read expected-checks list: {exc}")
    if not expected and not problems:
        problems.append("expected-checks list is empty")

    if args.dir.is_dir():
        records = load_records(args.dir, problems)
    else:
        records = {}
        problems.append("no evidence was downloaded")

    for name in expected:
        rec = records.get(name)
        if rec is None:
            problems.append(f"MISSING evidence: {name}")
        elif rec.get("status") != "PASS":
            problems.append(f"FAIL: {name} (exit {rec.get('exit_code')})")

    head_shas = sorted({str(r.get("head_sha", "unknown")) for r in records.values()})
    if len(head_shas) > 1:
        problems.append(f"evidence comes from different commits: {head_shas}")

    server, repo, run_id = (os.environ.get(k, "") for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
    bundle: dict[str, Any] = {
        "schema": "ai-pr-gate-evidence/v1",
        "head_sha": head_shas[0] if len(head_shas) == 1 else ("mixed" if head_shas else "unknown"),
        "base_sha": os.environ.get("BASE_SHA", ""),
        "run_url": f"{server}/{repo}/actions/runs/{run_id}" if server and repo and run_id else "",
        "overall_status": "PASS" if not problems else "FAIL",
        "problems": problems,
        "expected_checks": expected,
        "unexpected_checks": sorted(set(records) - set(expected)),
        "checks": [records[n] for n in sorted(records)],
    }
    canonical = json.dumps(bundle, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    bundle["evidence_digest_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "evidence.json").write_text(json.dumps(bundle, indent=2, sort_keys=True), encoding="utf-8")
    (args.out / "summary.md").write_text(render_summary(bundle), encoding="utf-8")
    print(f"Evidence bundle: {bundle['overall_status']} ({len(records)} checks, {len(problems)} problems)")
    for p in problems:
        print(f"::error::{p}")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
