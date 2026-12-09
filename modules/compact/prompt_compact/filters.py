"""Deterministic tool and command output compactors (stdlib-only).

Supports the core coding command families:
- Git: git status, git diff, git log
- Tests: pytest, unittest, jest/vitest/npm|pnpm|yarn test, go test, cargo test
- Search & listing: rg, grep, ls, find
- Linters & builds: ruff, mypy, eslint, tsc, cargo build/clippy/check, npm|pnpm|yarn build
- Generic fallback: ANSI stripping, carriage-return collapse, duplicate folding, head+tail truncation
"""

from __future__ import annotations

import re
from collections import OrderedDict

from .tokens import CompactionResult, measure

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
_LOCKFILES = (
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "uv.lock",
    "Cargo.lock",
    "poetry.lock",
    "go.sum",
)


def strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences."""
    return _ANSI_RE.sub("", text)


def collapse_carriage_returns(text: str) -> str:
    """Normalize CRLF and collapse overwritten progress lines using bare CR."""
    text = text.replace("\r\n", "\n")
    out: list[str] = []
    for line in text.split("\n"):
        if "\r" in line:
            parts = [p for p in line.split("\r") if p]
            out.append(parts[-1] if parts else "")
        else:
            out.append(line)
    return "\n".join(out)


def clean_lines(text: str) -> list[str]:
    """Strip ANSI, collapse carriage returns, and trim trailing spaces."""
    cleaned = collapse_carriage_returns(strip_ansi(text))
    return [line.rstrip() for line in cleaned.splitlines()]


def fold_duplicate_lines(lines: list[str]) -> tuple[list[str], int]:
    """Fold runs of 3+ identical consecutive lines into one line with a count."""
    out: list[str] = []
    omitted = 0
    i = 0
    n = len(lines)
    while i < n:
        j = i + 1
        while j < n and lines[j] == lines[i]:
            j += 1
        run = j - i
        if run >= 3 and lines[i].strip():
            out.append(f"{lines[i]}  (x{run})")
            omitted += run - 1
        else:
            out.extend(lines[i:j])
        i = j
    return out, omitted


def collapse_blank_lines(lines: list[str]) -> list[str]:
    """Collapse multiple consecutive blank lines into one and strip outer blanks."""
    out: list[str] = []
    prev_blank = False
    for line in lines:
        blank = not line.strip()
        if blank:
            if not prev_blank and out:
                out.append("")
            prev_blank = True
        else:
            out.append(line)
            prev_blank = False
    while out and not out[-1].strip():
        out.pop()
    return out


def head_tail_truncate(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    """Keep head and tail lines when exceeding max_lines, reporting omitted count."""
    if max_lines <= 0 or len(lines) <= max_lines:
        return lines, 0
    if max_lines <= 4:
        omitted = len(lines) - max_lines
        return lines[:max_lines], omitted
    head = max(1, int((max_lines - 1) * 0.65))
    tail = max(1, (max_lines - 1) - head)
    omitted = len(lines) - (head + tail)
    return [*lines[:head], f"... ({omitted} lines omitted) ...", *lines[-tail:]], omitted


def _filter_generic(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    folded, omitted1 = fold_duplicate_lines(lines)
    collapsed = collapse_blank_lines(folded)
    truncated, omitted2 = head_tail_truncate(collapsed, max_lines)
    return truncated, omitted1 + omitted2


def _filter_git_status(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    out: list[str] = []
    omitted = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('(use "git ') or stripped.startswith("no changes added to commit"):
            omitted += 1
            continue
        if stripped in (
            "Changes to be committed:",
            "Changes not staged for commit:",
            "Untracked files:",
            "Unmerged paths:",
        ):
            out.append(stripped)
            continue
        if stripped:
            out.append(line)
    truncated, omitted2 = head_tail_truncate(out, max_lines)
    return truncated, omitted + omitted2


def _is_lockfile_header(header: str) -> bool:
    return any(name in header for name in _LOCKFILES)


def _filter_git_diff(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    out: list[str] = []
    omitted = 0
    skip_lockfile = False
    context_run = 0
    for line in lines:
        if line.startswith("diff --git "):
            skip_lockfile = _is_lockfile_header(line)
            context_run = 0
            out.append(line)
            if skip_lockfile:
                out.append("... (lockfile diff omitted)")
            continue
        if skip_lockfile:
            omitted += 1
            continue
        if line.startswith(("index ", "--- ", "+++ ", "@@ ", "new file ", "deleted file ", "rename ")):
            context_run = 0
            out.append(line)
            continue
        if line.startswith(("+", "-")):
            context_run = 0
            if len(line) > 300:
                out.append(f"{line[:260]} ... (+{len(line) - 260} chars)")
            else:
                out.append(line)
            continue
        # Unchanged context line
        context_run += 1
        if context_run <= 2:
            out.append(line)
        else:
            omitted += 1
    truncated, omitted2 = head_tail_truncate(out, max_lines)
    return truncated, omitted + omitted2


def _filter_git_log(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    """Condense multi-line `git log` blocks into one-line summaries; keep oneline logs intact."""
    if not any(line.startswith("commit ") for line in lines):
        return _filter_generic(lines, max_lines)
    entries: list[str] = []
    omitted = 0
    sha = ""
    author = ""
    date = ""
    subject = ""

    def flush() -> None:
        nonlocal sha, author, date, subject
        if sha:
            meta = " ".join(p for p in (sha[:8], date, author) if p)
            entries.append(f"{meta}: {subject}" if subject else meta)
        sha = author = date = subject = ""

    for line in lines:
        if line.startswith("commit "):
            flush()
            sha = line[len("commit ") :].strip().split()[0]
        elif line.startswith("Author:"):
            raw_author = line[len("Author:") :].strip()
            author = raw_author.split("<", 1)[0].strip() or raw_author
        elif line.startswith("Date:"):
            date = line[len("Date:") :].strip()[:16]
        elif line.startswith("Merge:") or not line.strip():
            omitted += 1
        elif not subject:
            subject = line.strip()
        else:
            omitted += 1
    flush()
    truncated, omitted2 = head_tail_truncate(entries, max_lines)
    return truncated, omitted + omitted2


def _filter_pytest(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    out: list[str] = []
    omitted = 0
    passed_count = 0
    in_failures = False
    for line in lines:
        s = line.strip()
        if s.startswith(("platform ", "cachedir:", "rootdir:", "configfile:", "plugins:", "collecting ...")):
            omitted += 1
            continue
        if re.match(r"^=+ (FAILURES|ERRORS|short test summary info) =+$", s):
            in_failures = True
            out.append(line)
            continue
        if not in_failures and (re.search(r"\bPASSED\b", s) or re.fullmatch(r"[\.s]+(?:\s+\[\s*\d+%\])?", s)):
            passed_count += 1
            omitted += 1
            continue
        out.append(line)
    if passed_count > 0:
        out.insert(0, f"({passed_count} passing output lines collapsed)")
    collapsed = collapse_blank_lines(out)
    truncated, omitted2 = head_tail_truncate(collapsed, max_lines)
    return truncated, omitted + omitted2


def _filter_unittest(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    out: list[str] = []
    omitted = 0
    ok_count = 0
    for line in lines:
        s = line.strip()
        if s.endswith("... ok") or re.fullmatch(r"[\.s]+", s):
            ok_count += 1
            omitted += 1
            continue
        out.append(line)
    if ok_count > 0:
        out.insert(0, f"({ok_count} passing test lines collapsed)")
    collapsed = collapse_blank_lines(out)
    truncated, omitted2 = head_tail_truncate(collapsed, max_lines)
    return truncated, omitted + omitted2


def _filter_js_test(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    out: list[str] = []
    omitted = 0
    pass_files = 0
    for line in lines:
        s = line.strip()
        if re.match(r"^(PASS|✓|✔)\s+", s):
            pass_files += 1
            omitted += 1
            continue
        if s.startswith(("> ", "RUN  v")):
            omitted += 1
            continue
        out.append(line)
    if pass_files > 0:
        out.insert(0, f"({pass_files} passing test lines collapsed)")
    collapsed = collapse_blank_lines(out)
    truncated, omitted2 = head_tail_truncate(collapsed, max_lines)
    return truncated, omitted + omitted2


def _filter_go_test(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    out: list[str] = []
    omitted = 0
    passed = 0
    for line in lines:
        s = line.strip()
        if s.startswith(("=== RUN", "=== PAUSE", "=== CONT", "--- PASS:")):
            if s.startswith("--- PASS:"):
                passed += 1
            omitted += 1
            continue
        out.append(line)
    if passed > 0:
        out.insert(0, f"({passed} passing go tests collapsed)")
    collapsed = collapse_blank_lines(out)
    truncated, omitted2 = head_tail_truncate(collapsed, max_lines)
    return truncated, omitted + omitted2


def _filter_cargo_test(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    out: list[str] = []
    omitted = 0
    passed = 0
    for line in lines:
        s = line.strip()
        if s.startswith(("Compiling ", "Downloading ", "Fresh ", "Checking ")):
            omitted += 1
            continue
        if s.startswith("test ") and s.endswith(" ... ok"):
            passed += 1
            omitted += 1
            continue
        out.append(line)
    if passed > 0:
        out.insert(0, f"({passed} passing cargo tests collapsed)")
    collapsed = collapse_blank_lines(out)
    truncated, omitted2 = head_tail_truncate(collapsed, max_lines)
    return truncated, omitted + omitted2


def _filter_search(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    """Group rg/grep path:line:match results by file and cap noisy files."""
    grouped: OrderedDict[str, list[str]] = OrderedDict()
    other: list[str] = []
    omitted = 0
    per_file_cap = 15
    for line in lines:
        m = re.match(r"^([^:\s][^:]*):(\d+):(.*)$", line)
        if m:
            path, lineno, content = m.group(1), m.group(2), m.group(3).strip()
            if len(content) > 180:
                content = f"{content[:160]}..."
            grouped.setdefault(path, []).append(f"  {lineno}: {content}")
        elif line.strip():
            other.append(line)
    if not grouped:
        return _filter_generic(lines, max_lines)
    out: list[str] = []
    for path, matches in grouped.items():
        out.append(f"{path} ({len(matches)} matches):")
        if len(matches) > per_file_cap:
            out.extend(matches[:per_file_cap])
            extra = len(matches) - per_file_cap
            out.append(f"  ... (+{extra} more matches)")
            omitted += extra
        else:
            out.extend(matches)
    out.extend(other)
    truncated, omitted2 = head_tail_truncate(out, max_lines)
    return truncated, omitted + omitted2


def _filter_listing(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    """Compact verbose `ls -la` or long `find` listings."""
    out: list[str] = []
    omitted = 0
    for line in lines:
        s = line.strip()
        if not s or s.startswith("total "):
            omitted += 1
            continue
        # Compact `ls -l` rows: keep permissions-type, size, and name
        m = re.match(r"^([dlcbps-][rwxstST-]{9}[@+.]?)\s+\d+\s+\S+\s+\S+\s+(\S+)\s+\S+\s+\S+\s+\S+\s+(.+)$", s)
        if m:
            kind = "d" if m.group(1).startswith("d") else ("l" if m.group(1).startswith("l") else "-")
            out.append(f"{kind} {m.group(2):>7} {m.group(3)}")
        else:
            out.append(s)
    truncated, omitted2 = head_tail_truncate(out, max_lines)
    return truncated, omitted + omitted2


def _filter_lint(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    """Deduplicate linter/typechecker diagnostics while dropping help footers."""
    out: list[str] = []
    seen: set[str] = set()
    omitted = 0
    for line in lines:
        s = line.strip()
        if not s:
            continue
        if s.startswith(("help:", "For more information", "See https://")):
            omitted += 1
            continue
        if s in seen and re.match(r"^[^:\s]+:\d+:", s):
            omitted += 1
            continue
        seen.add(s)
        out.append(line)
    truncated, omitted2 = head_tail_truncate(out, max_lines)
    return truncated, omitted + omitted2


def _filter_build(lines: list[str], max_lines: int) -> tuple[list[str], int]:
    """Strip progress/compiling chatter from cargo/npm builds; keep errors and summary."""
    out: list[str] = []
    omitted = 0
    skipped_steps = 0
    for line in lines:
        s = line.strip()
        if s.startswith(("Compiling ", "Downloading ", "Updating ", "Fresh ", "Locking ", "added ", "audited ")):
            skipped_steps += 1
            omitted += 1
            continue
        out.append(line)
    if skipped_steps > 0:
        out.insert(0, f"({skipped_steps} build progress lines collapsed)")
    collapsed = collapse_blank_lines(out)
    truncated, omitted2 = head_tail_truncate(collapsed, max_lines)
    return truncated, omitted + omitted2


def compact_command_output(
    text: str,
    command_key: str = "generic",
    max_lines: int = 120,
) -> CompactionResult:
    """Compact stdout/stderr for a classified command key."""
    if not text:
        return measure(text, "", 0)
    lines = clean_lines(text)
    key = command_key.lower().strip()
    if key == "git status":
        out_lines, omitted = _filter_git_status(lines, max_lines)
    elif key == "git diff":
        out_lines, omitted = _filter_git_diff(lines, max_lines)
    elif key == "git log":
        out_lines, omitted = _filter_git_log(lines, max_lines)
    elif key == "pytest":
        out_lines, omitted = _filter_pytest(lines, max_lines)
    elif key == "unittest":
        out_lines, omitted = _filter_unittest(lines, max_lines)
    elif key in ("jest", "vitest", "npm test", "pnpm test", "yarn test"):
        out_lines, omitted = _filter_js_test(lines, max_lines)
    elif key == "go test":
        out_lines, omitted = _filter_go_test(lines, max_lines)
    elif key == "cargo test":
        out_lines, omitted = _filter_cargo_test(lines, max_lines)
    elif key in ("rg", "grep"):
        out_lines, omitted = _filter_search(lines, max_lines)
    elif key in ("ls", "find"):
        out_lines, omitted = _filter_listing(lines, max_lines)
    elif key in ("ruff", "mypy", "eslint", "tsc"):
        out_lines, omitted = _filter_lint(lines, max_lines)
    elif key in ("cargo build", "cargo clippy", "cargo check", "npm build", "pnpm build", "yarn build"):
        out_lines, omitted = _filter_build(lines, max_lines)
    else:
        out_lines, omitted = _filter_generic(lines, max_lines)

    compacted = "\n".join(out_lines)
    if text.endswith("\n") and compacted:
        compacted += "\n"
    return measure(text, compacted, omitted)
