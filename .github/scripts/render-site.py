#!/usr/bin/env python3
"""Render docs/ into the site: fill {{VERSION}} and the What's new chapter.

usage: render-site.py <version> <site-dir> <whats-new.md> [max-releases]
Runs at deploy time so the page needs no JavaScript.
"""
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


def render(rels, version, limit):
    shown = sorted((r for r in rels if vkey(r["v"]) <= vkey(version)),
                   key=lambda r: vkey(r["v"]), reverse=True)[:limit]
    out = []
    for r in shown:
        out.append(f'<h3>{r["v"]}' + (f' <span class="note">({html.escape(r["date"])})</span>' if r["date"] else "") + "</h3>")
        if r.get("text"):
            out.append(f'<p>{inline(r["text"])}</p>')
        for name in ("Added", "Changed", "Fixed"):
            items = r["sec"].get(name)
            if items:
                out.append(f"<p><strong>{name}</strong></p><ul>" + "".join(f"<li>{inline(i)}</li>" for i in items) + "</ul>")
    return "\n".join(out) or "<p>No release notes yet.</p>"


def main():
    version, site, notes = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    limit = int(sys.argv[4]) if len(sys.argv) > 4 else 5
    page = site / "index.html"
    s = page.read_text(encoding="utf-8")
    s = s.replace("{{WHATS_NEW}}", render(parse(notes.read_text(encoding="utf-8")), version, limit))
    s = s.replace("{{VERSION}}", version)
    left = re.findall(r"\{\{[A-Z_]+\}\}", s)
    if left:
        sys.exit(f"unfilled placeholders: {sorted(set(left))}")
    page.write_text(s, encoding="utf-8")


main()
