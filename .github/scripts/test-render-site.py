#!/usr/bin/env python3
"""Tests for render-site.py. Run: python3 -I .github/scripts/test-render-site.py"""
import importlib.util
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("render_site", here / "render-site.py")
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)

assert rs.classify(["feat(telemetry): add --info", "feat(compact): add guard", "feat(library): add sync", "feat(suite): add cli", "fix: stop crash", "Merge pull request #1"]) == {
    "Added": ["Telemetry: add --info", "Compact: add guard", "Library: add sync", "Suite: add cli"], "Fixed": ["Stop crash"]}
assert rs.classify(["ci: pin actions", "chore: x", "test: y", "refactor: z", "docs: w", "build: v"]) == {}

rels = [{"v": "1.2.0", "date": "d", "intro": [], "sec": {"Added": ["Curated"]}}]
released = [{"v": "1.2.1", "date": "d", "subjects": ["ci: x"]},
            {"v": "1.2.0", "date": "d", "subjects": ["feat: ignored"]},
            {"v": "1.1.0", "date": "d", "subjects": ["fix: a bug"]}]
html = rs.render(rs.merge(rels, released, "1.2.1", 5), "1.2.1", 5)
assert "Under-the-hood" in html and "Curated" in html and "ignored" not in html and "A bug" in html
assert html.index("1.2.1") < html.index("1.2.0") < html.index("1.1.0")
assert "1.2.1" not in rs.render(rs.merge(rels, released, "1.2.0", 5), "1.2.0", 5)
print("render-site tests passed")
