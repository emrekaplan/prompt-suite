#!/usr/bin/env python3
"""Fail if a PR adds an escape hatch that is not approved in .ci/suppressions-allowlist.toml.

Only lines ADDED by the PR (BASE...HEAD) are checked, so existing code never blocks a PR.
Fingerprint = sha256(rule, path, normalized line)[:16]. Exit codes: 0 ok, 1 unapproved, 2 internal error.
"""

from __future__ import annotations

import os

import argparse
import hashlib
import re
import sys
import tomllib
from pathlib import Path

from changed_lines import added_lines

PY = (".py",)
JS = (".js", ".mjs", ".cjs")
RULES: list[tuple[str, tuple[str, ...], re.Pattern[str]]] = [
    ("py-inline-suppression", PY,
     re.compile(r"(?i)#\s*(type:\s*ignore|pyright:\s*ignore|noqa|nosec|nosemgrep|pragma:\s*no\s*(cover|branch)|gitleaks:allow)\b")),
    ("py-test-skip", PY,
     re.compile(r"\b(unittest\.(skip\w*|expectedFailure)|self\.skipTest\(|pytest\.(mark\.(skip\w*|xfail)|skip\(|xfail\())")),
    ("py-typing-cast", PY, re.compile(r"\btyping\.cast\(|(?<![\w.])cast\(")),
    ("py-dynamic-exec", PY, re.compile(r"(?<![\w.])(eval|exec)\(")),
    ("py-tls-off", PY, re.compile(r"verify\s*=\s*False|_create_unverified_context|CERT_NONE")),
    ("js-inline-suppression", JS, re.compile(r"(?i)(eslint-disable|@ts-(ignore|nocheck)|nosemgrep|gitleaks:allow)")),
    ("js-test-skip", JS, re.compile(r"\b(describe|it|test)\.(skip|todo)\b|\b(xit|xdescribe)\(")),
    ("workflow-tool-off", (".yml", ".yaml"), re.compile(r"continue-on-error:\s*true|(?i:gitleaks:allow)")),
]


def fingerprint(rule: str, path: str, text: str) -> str:
    return hashlib.sha256(f"{rule}\n{path}\n{' '.join(text.split())}".encode()).hexdigest()[:16]


def find(base: str) -> list[tuple[str, int, str, str]]:
    hits = []
    for path, lineno, text in added_lines(base):
        if path.startswith("scripts/ci/tests/"):
            continue  # fixtures for this audit's own tests
        for rule, suffixes, pattern in RULES:
            if path.endswith(suffixes) and pattern.search(text):
                hits.append((path, lineno, rule, fingerprint(rule, path, text)))
    return hits


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--allowlist", default=os.path.join(os.environ.get("GATE_CONFIG", ".ci"), "suppressions-allowlist.toml"))
    args = parser.parse_args()
    try:
        allow_path = Path(args.allowlist)
        allow = tomllib.loads(allow_path.read_text(encoding="utf-8")) if allow_path.exists() else {}
        hits = find(args.base)
    except Exception as exc:  # fail closed on anything unexpected
        print(f"::error::escape_hatch_audit internal error (fail-closed): {exc}")
        return 2
    approved = {e["fingerprint"] for e in allow.get("entry", []) if "fingerprint" in e}
    bad = [h for h in hits if h[3] not in approved]
    if bad:
        print("::error::Unapproved escape hatches introduced by this PR:")
        for path, lineno, rule, fp in bad:
            print(f'{path}:{lineno}  rule={rule}  fingerprint="{fp}"')
            print(f'    -> fix it, or have a code owner add [[entry]] fingerprint="{fp}" rule="{rule}" path="{path}" reason="..."')
        return 1
    print(f"Escape-hatch audit passed ({len(hits)} approved, 0 unapproved).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
