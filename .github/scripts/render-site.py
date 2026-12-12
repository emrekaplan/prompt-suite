#!/usr/bin/env python3
"""Render docs/ into the site: fill {{VERSION}} and the What's new chapter.

usage: render-site.py <version> <site-dir> <whats-new.md> [max-releases] [--repo OWNER/NAME]
Runs at deploy time so the page needs no JavaScript.

Every published release gets a What's new entry. A curated section in
whats-new.md wins; with --repo, any release without one is generated from the
commit titles between its tag and the previous release (needs the gh CLI).
"""
import json
import subprocess
import html
import re
import sys
from pathlib import Path


def vkey(v):
    return tuple(int(p) for p in v.split("."))


def parse(text):
    rels, cur, sec = [], None, None
    for line in text.splitlines():
        m = re.match(r"##\s+(\d+\.\d+\.\d+)\s*(?:-\s*(\S+))?\s*$", line)
        if m:
            cur = {"v": m[1], "date": m[2] or "", "intro": [], "sec": {}}
            rels.append(cur)
            sec = None
        elif cur and (m := re.match(r"###\s+(\w+)\s*$", line)):
            sec = cur["sec"].setdefault(m[1], [])
        elif cur and line.startswith("- "):
            (sec if sec is not None else cur["intro"]).append(line[2:].strip())
        elif cur and line.strip() and sec is None:
            cur["intro"].append(None)
            cur["text"] = line.strip()
    return rels


def inline(s):
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", html.escape(s, quote=False))


UNDER_THE_HOOD = "Under-the-hood improvements: no visible changes in this release."
SCOPES = {"telemetry": "Telemetry", "router": "Router", "compact": "Compact", "library": "Library", "shield": "Shield", "suite": "Suite"}


def classify(subjects):
    """Turn commit titles into {Added|Changed|Fixed: [text]} in plain words.

    feat -> Added, fix -> Fixed, perf -> Changed. docs, ci, chore, test,
    refactor, build, style and unprefixed titles (merges) stay under the hood.
    """
    sec, seen = {}, set()
    for subj in subjects:
        m = re.match(r"(\w+)(?:\(([\w-]+)\))?(!)?:\s*(.+)$", subj.strip())
        if not m:
            continue
        kind, scope, _, text = m.groups()
        name = {"feat": "Added", "fix": "Fixed", "perf": "Changed"}.get(kind)
        if not name:
            continue
        text = text[0].upper() + text[1:]
        if scope in SCOPES:
            text = f"{SCOPES[scope]}: {text[0].lower() + text[1:]}" if not text.startswith(SCOPES[scope]) else text
        if text not in seen:
            seen.add(text)
            sec.setdefault(name, []).append(text.rstrip("."))
    return sec


def gh(*args):
    return json.loads(subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout)


def fetch_releases(repo, limit):
    """Newest-first [{v, date, subjects}] keyed by real release tags (versions may skip)."""
    rels = [r for r in gh(f"repos/{repo}/releases?per_page={limit + 1}")
            if re.fullmatch(r"v\d+\.\d+\.\d+", r["tag_name"])]
    out = []
    for i, r in enumerate(rels[:limit]):
        subjects = []
        if i + 1 < len(rels):
            cmp_ = gh(f"repos/{repo}/compare/{rels[i + 1]['tag_name']}...{r['tag_name']}")
            subjects = [c["commit"]["message"].splitlines()[0] for c in cmp_["commits"]]
        out.append({"v": r["tag_name"][1:], "date": r["published_at"][:10], "subjects": subjects})
    return out


def merge(curated, released, version, limit):
    """Curated entries win; every other release is generated from its commits."""
    by_v = {r["v"]: r for r in curated}
    entries = []
    for rel in released:
        if rel["v"] in by_v:
            entries.append(by_v.pop(rel["v"]))
        else:
            entries.append({"v": rel["v"], "date": rel["date"], "intro": [],
                            "sec": classify(rel["subjects"]), "generated": True})
    entries += by_v.values()  # curated-only (e.g. not fetched): still shown
    return [e for e in entries if vkey(e["v"]) <= vkey(version)]


def render(rels, version, limit):
    shown = sorted((r for r in rels if vkey(r["v"]) <= vkey(version)),
                   key=lambda r: vkey(r["v"]), reverse=True)[:limit]
    out = []
    for r in shown:
        out.append(f'<h3>{r["v"]}' + (f' <span class="note">({html.escape(r["date"])})</span>' if r["date"] else "") + "</h3>")
        if r.get("text"):
            out.append(f'<p>{inline(r["text"])}</p>')
        if r.get("generated") and not r["sec"]:
            out.append(f"<p>{UNDER_THE_HOOD}</p>")
        for name in ("Added", "Changed", "Fixed"):
            items = r["sec"].get(name)
            if items:
                out.append(f"<p><strong>{name}</strong></p><ul>" + "".join(f"<li>{inline(i)}</li>" for i in items) + "</ul>")
    return "\n".join(out) or "<p>No release notes yet.</p>"


def main():
    args = sys.argv[1:]
    repo = None
    if "--repo" in args:
        i = args.index("--repo")
        repo = args[i + 1]
        del args[i:i + 2]
    version, site, notes = args[0], Path(args[1]), Path(args[2])
    limit = int(args[3]) if len(args) > 3 else 5
    page = site / "index.html"
    s = page.read_text(encoding="utf-8")
    rels = parse(notes.read_text(encoding="utf-8"))
    if repo:
        rels = merge(rels, fetch_releases(repo, limit), version, limit)
    s = s.replace("{{WHATS_NEW}}", render(rels, version, limit))
    s = s.replace("{{VERSION}}", version)
    left = re.findall(r"\{\{[A-Z_]+\}\}", s)
    if left:
        sys.exit(f"unfilled placeholders: {sorted(set(left))}")
    page.write_text(s, encoding="utf-8")



if __name__ == "__main__":
    main()
