"""Run unit tests and enforce standard-library line and branch coverage targets."""

from __future__ import annotations

import argparse
import contextlib
import dis
import io
import os
import re
import shutil
import sys
import trace
import unittest
from pathlib import Path
from types import CodeType

MIN_COVERAGE = 98.0
MIN_BRANCH_COVERAGE = 94.0
_CONDITIONAL_JUMPS = {"FOR_ITER"}


def _norm_path(path: str | Path) -> str:
    return os.path.normcase(os.path.realpath(str(path)))


def _conditional_jumps():
    if not _CONDITIONAL_JUMPS:
        _CONDITIONAL_JUMPS.update({"FOR_ITER"})
    for name in dis.opmap:
        if "JUMP_IF" in name or name.startswith("POP_JUMP"):
            _CONDITIONAL_JUMPS.add(name)
    return _CONDITIONAL_JUMPS


def _line_at(instructions, offset):
    line = None
    for instruction in instructions:
        if instruction.offset > offset:
            break
        position = getattr(instruction, "positions", None)
        candidate = getattr(position, "lineno", None)
        if not isinstance(candidate, int) or isinstance(candidate, bool):
            candidate = instruction.starts_line
        if isinstance(candidate, int) and not isinstance(candidate, bool) and candidate > 0:
            line = candidate
    target = next((i for i in instructions if i.offset == offset), None)
    if target:
        position = getattr(target, "positions", None)
        candidate = getattr(position, "lineno", None)
        if not isinstance(candidate, int) or isinstance(candidate, bool):
            candidate = target.starts_line
        if isinstance(candidate, int) and not isinstance(candidate, bool) and candidate > 0:
            return candidate
    return line


def _code_branch_arcs(code: CodeType, path: str):
    arcs = set()
    instructions = list(dis.get_instructions(code))
    line_by_offset = {i.offset: _line_at(instructions, i.offset) for i in instructions}
    for index, instruction in enumerate(instructions):
        if instruction.opname not in _conditional_jumps():
            continue
        source = line_by_offset.get(instruction.offset)
        if source is None:
            continue
        destinations = []
        if isinstance(instruction.argval, int):
            destinations.append(_line_at(instructions, instruction.argval) or -1)
        fallthrough = next(
            (
                line
                for i in instructions[index + 1 :]
                if (line := _line_at(instructions, i.offset)) != source
            ),
            -1,
        )
        destinations.append(fallthrough)
        destinations = [destination for destination in set(destinations) if destination != source]
        if len(set(destinations)) > 1:
            arcs.update((path, source, destination) for destination in destinations)
    for value in code.co_consts:
        if isinstance(value, CodeType) and value.co_name != "__annotate__":
            arcs.update(_code_branch_arcs(value, path))
    return arcs


class BranchTrace(trace.Trace):
    """Extend stdlib line tracing with line-to-line branch-arc observations."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.branch_arcs = set()
        self.last_lines = {}

    def globaltrace_lt(self, frame, event, arg):
        local = super().globaltrace_lt(frame, event, arg)
        return self.localtrace_branch if local is not None else None

    def localtrace_branch(self, frame, event, arg):
        trace.Trace.localtrace_count(self, frame, event, arg)
        if event == "line":
            filename = frame.f_code.co_filename
            previous = self.last_lines.get(frame)
            if previous is not None:
                self.branch_arcs.add((filename, previous, frame.f_lineno))
            self.last_lines[frame] = frame.f_lineno
        elif event == "return":
            filename = frame.f_code.co_filename
            previous = self.last_lines.pop(frame, None)
            if previous is not None:
                self.branch_arcs.add((filename, previous, -1))
        return self.localtrace_branch


def branch_denominator(package_root: Path):
    arcs = set()
    for path in sorted(package_root.glob("*.py")):
        if path.name == "__main__.py":
            continue
        code = compile(path.read_text(encoding="utf-8"), str(path), "exec")
        arcs.update(_code_branch_arcs(code, _norm_path(path)))
    return arcs


def _annotate_only_lines(path: Path) -> set[int]:
    """Return line numbers present only in deferred __annotate__ code objects (Python 3.14+ PEP 649/749)."""
    code = compile(path.read_text(encoding="utf-8"), str(path), "exec")
    normal: set[int] = set()
    annotate: set[int] = set()

    def walk(c: CodeType, in_annotate: bool) -> None:
        is_ann = in_annotate or c.co_name == "__annotate__"
        target = annotate if is_ann else normal
        for _, lineno in dis.findlinestarts(c):
            if lineno is not None:
                target.add(lineno)
        for const in c.co_consts:
            if isinstance(const, CodeType):
                walk(const, is_ann)

    walk(code, False)
    return annotate - normal


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "project_dir",
        nargs="?",
        default=".",
        help="tool directory containing tests/ and the target package (default: current directory)",
    )
    parser.add_argument(
        "--package",
        help="Python package directory name (default: promptsuite_<tool_dir_name>)",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="report line and branch coverage without failing their gates",
    )
    parser.add_argument(
        "--show-missed",
        action="store_true",
        help="print missed lines per file",
    )
    args = parser.parse_args()
    project_root = Path(args.project_dir).resolve()
    package = args.package or ("promptsuite" if project_root.name == "suite" else f"promptsuite_{project_root.name}")
    package_root = project_root / package
    if not package_root.is_dir():
        print(f"Package directory not found: {package_root}")
        return 1

    label = project_root.name.capitalize()
    os.chdir(project_root)
    tests_dir = project_root / "tests"
    if tests_dir.is_dir():
        sys.path.insert(0, str(tests_dir))
    sys.path.insert(0, str(project_root))
    tracer = BranchTrace(count=True, trace=False, ignoredirs=[sys.prefix, sys.exec_prefix])
    results = []

    def run_tests():
        suite = unittest.defaultTestLoader.discover("tests")
        results.append(unittest.TextTestRunner(verbosity=1).run(suite))

    tracer.runfunc(run_tests)
    if not results[0].wasSuccessful():
        return 1

    report_dir = project_root / ".coverage-reports"
    if report_dir.exists():
        shutil.rmtree(report_dir)
    report_dir.mkdir()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            tracer.results().write_results(summary=True, coverdir=report_dir)

        covered = missed = 0
        all_reports = list(report_dir.glob("*.cover"))
        if not all_reports:
            print(f"No coverage reports generated in {report_dir}")
            return 1
        reports = [
            report
            for report in all_reports
            if (f".{package}." in report.name or report.name.startswith(f"{package}."))
            and not report.name.endswith("__main__.cover")
        ]
        if not reports:
            print(
                f"No {project_root.name} package reports found: "
                f"{[report.name for report in all_reports]}"
            )
            return 1
        annotate_by_suffix: list[tuple[str, set[int]]] = []
        for py_path in sorted(package_root.rglob("*.py")):
            if py_path.name == "__main__.py":
                continue
            rel_mod = ".".join((package, *py_path.relative_to(package_root).with_suffix("").parts))
            ann_lines = _annotate_only_lines(py_path)
            if ann_lines:
                annotate_by_suffix.append((f"{rel_mod}.cover", ann_lines))
        for report in sorted(reports):
            ignored_lines: set[int] = set()
            for suffix, ann_lines in annotate_by_suffix:
                if report.name == suffix or report.name.endswith("." + suffix):
                    ignored_lines = ann_lines
                    break
            missed_lines = []
            for lineno, line in enumerate(report.read_text(encoding="utf-8").splitlines(), 1):
                if re.match(r"^\s*\d+:", line):
                    covered += 1
                elif line.startswith(">>>>>>") and lineno not in ignored_lines:
                    missed += 1
                    missed_lines.append((lineno, line))
            if args.show_missed and missed_lines:
                print(f"MISSED in {report.name}:")
                for ln, txt in missed_lines:
                    print(f"  L{ln}: {txt}")
    finally:
        shutil.rmtree(report_dir, ignore_errors=True)

    total = covered + missed
    percentage = 100 * covered / total if total else 0
    norm_cache: dict[str, str] = {}
    taken_arcs = set()
    for fn, src, dst in tracer.branch_arcs:
        norm = norm_cache.get(fn)
        if norm is None:
            norm = "" if fn.startswith("<") else _norm_path(fn)
            norm_cache[fn] = norm
        if norm:
            taken_arcs.add((norm, src, dst))
    possible_branches = branch_denominator(package_root)
    taken_branches = possible_branches & taken_arcs
    branch_total = len(possible_branches)
    branch_percentage = 100 * len(taken_branches) / branch_total if branch_total else 0
    print(
        f"{label} package line coverage:   {percentage:.2f}% ({covered}/{total}) "
        f"[threshold {MIN_COVERAGE:.2f}%]"
    )
    print(
        f"{label} package branch coverage: {branch_percentage:.2f}% "
        f"({len(taken_branches)}/{branch_total}) [threshold {MIN_BRANCH_COVERAGE:.2f}%]"
    )
    if args.report_only:
        return 0
    failures = []
    if percentage < MIN_COVERAGE:
        failures.append(f"line coverage {percentage:.2f}% is below {MIN_COVERAGE:.2f}%")
    if branch_percentage < MIN_BRANCH_COVERAGE:
        failures.append(f"branch coverage {branch_percentage:.2f}% is below {MIN_BRANCH_COVERAGE:.2f}%")
    if failures:
        print("Coverage gate failed: " + "; ".join(failures))
        return 1
    print("Coverage gates passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
