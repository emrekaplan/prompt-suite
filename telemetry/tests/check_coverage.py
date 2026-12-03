"""Run unit tests and enforce the telemetry package's standard-library line-coverage target."""

import contextlib
import io
import os
import re
import sys
import tempfile
import trace
import unittest
from pathlib import Path


MIN_COVERAGE = 90.0


def main():
    project_root = Path(__file__).resolve().parents[1]
    os.chdir(project_root)
    sys.path.insert(0, str(project_root))
    tracer = trace.Trace(count=True, trace=False, ignoredirs=[sys.prefix, sys.exec_prefix])
    results = []

    def run_tests():
        suite = unittest.defaultTestLoader.discover("tests")
        results.append(unittest.TextTestRunner(verbosity=1).run(suite))

    tracer.runfunc(run_tests)
    if not results[0].wasSuccessful():
        return 1

    with tempfile.TemporaryDirectory() as temp_dir:
        with contextlib.redirect_stdout(io.StringIO()):
            tracer.results().write_results(summary=True, coverdir=temp_dir)

        covered = missed = 0
        all_reports = list(Path(temp_dir).glob("*.cover"))
        if not all_reports:
            print(f"No coverage reports generated in {temp_dir}")
            return 1
        reports = [
            report for report in all_reports
            if ".prompt_telemetry." in report.name or report.name.startswith("prompt_telemetry.")
        ]
        if not reports:
            print(f"No telemetry package reports found: {[report.name for report in all_reports]}")
            return 1
        for report in reports:
            for line in report.read_text().splitlines():
                if re.match(r"^\s*\d+:", line):
                    covered += 1
                elif line.startswith(">>>>>>"):
                    missed += 1

    total = covered + missed
    percentage = 100 * covered / total if total else 0
    print(f"Telemetry package line coverage: {percentage:.2f}% ({covered}/{total})")
    return 0 if percentage > MIN_COVERAGE else 1


if __name__ == "__main__":
    raise SystemExit(main())
