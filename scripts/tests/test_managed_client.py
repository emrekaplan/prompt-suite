"""Guardrails for IT-managed clients: no exe launchers, no shell injection surface, no obfuscation.

Fails the build if shipped code adds a console-script entry point, a shell=True call, dynamic
code execution, native-library or registry access, or a download-and-run step.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
PY_TOOLS = ("telemetry", "compact", "library", "shield", "estimate", "flightlog", "suite")

# Applies to shipped package code and the installer, not to tests or the rules that *detect* these.
FORBIDDEN = {
    "shell=True": re.compile(r"shell\s*=\s*True"),
    "os.system": re.compile(r"\bos\.system\("),
    "eval/exec": re.compile(r"(?<![\w.])(?:eval|exec)\("),
    "ctypes": re.compile(r"^\s*(?:import|from)\s+ctypes\b", re.MULTILINE),
    "winreg": re.compile(r"^\s*(?:import|from)\s+winreg\b", re.MULTILINE),
    "pickle/marshal": re.compile(r"^\s*(?:import|from)\s+(?:pickle|marshal)\b", re.MULTILINE),
    "base64 payloads": re.compile(r"^\s*(?:import|from)\s+base64\b", re.MULTILINE),
    "inline python -c": re.compile(r"sys\.executable\s*,\s*[\"']-c[\"']"),
    "execution-policy bypass": re.compile(r"ExecutionPolicy\s+Bypass|Invoke-Expression|\biex\b", re.IGNORECASE),
}
# shield's rule table names these words on purpose (it blocks them); the installer scans itself too.
ALLOWED_FILES = {"rules.py", "test_managed_client.py"}


def shipped_files() -> list[Path]:
    files: list[Path] = []
    for tool in PY_TOOLS:
        files += [p for p in (TOOLS / tool / _pkg(tool)).rglob("*.py") if "build" not in p.parts]
    files += [ROOT / "scripts" / "install.py"]
    return files


def _pkg(tool: str) -> str:
    return "promptsuite" if tool == "suite" else f"promptsuite_{tool}"


class ManagedClientTests(unittest.TestCase):
    def test_no_console_script_entry_points(self) -> None:
        for tool in PY_TOOLS:
            text = (TOOLS / tool / "pyproject.toml").read_text(encoding="utf-8")
            self.assertNotIn("[project.scripts]", text, f"{tool}: console scripts create .exe launchers")
            self.assertNotIn("gui-scripts", text, tool)
            self.assertTrue(
                (TOOLS / tool / _pkg(tool) / "__main__.py").is_file(), f"{tool}: needs `python -m {_pkg(tool)}`"
            )

    def test_no_risky_constructs_in_shipped_code(self) -> None:
        for path in shipped_files():
            if path.name in ALLOWED_FILES:
                continue
            text = path.read_text(encoding="utf-8")
            for label, pattern in FORBIDDEN.items():
                self.assertIsNone(pattern.search(text), f"{path.relative_to(ROOT)}: {label}")

    def test_no_executables_in_the_tree(self) -> None:
        bad = [
            p for ext in (".exe", ".dll", ".msi", ".scr", ".bat")
            for p in ROOT.rglob(f"*{ext}")
            if ".git" not in p.parts and "node_modules" not in p.parts
        ]
        self.assertEqual(bad, [], "binary or batch files are blocked on managed clients; ship scripts")

    def test_hook_templates_call_python_module(self) -> None:
        for tool in ("shield", "compact", "estimate", "telemetry", "flightlog"):
            text = (TOOLS / tool / _pkg(tool) / ("cli.py" if tool == "telemetry" else "install.py")).read_text(encoding="utf-8")
            self.assertIn("exec_hook", text, tool)
            self.assertNotRegex(text, r'"(?:exec|command)":\s*"promptsuite-', tool)

    def test_min_python_version_consistent(self) -> None:
        expected = "3.10"
        expected_tuple = "(3, 10)"
        expected_py = "py310"
        for tool in PY_TOOLS:
            text = (TOOLS / tool / "pyproject.toml").read_text(encoding="utf-8")
            self.assertRegex(text, rf'(?m)^requires-python\s*=\s*">={re.escape(expected)}"', tool)
            self.assertRegex(text, r"(?m)^dependencies\s*=\s*\[\]", tool)
            self.assertRegex(text, rf'(?m)^target-version\s*=\s*"{re.escape(expected_py)}"', tool)
            self.assertRegex(text, rf'(?m)^python_version\s*=\s*"{re.escape(expected)}"', tool)
        for rel, needle in (
            ("scripts/install.py", f"MIN_PYTHON = {expected_tuple}"),
            ("scripts/install.sh", expected_tuple),
            ("scripts/install.ps1", expected_tuple),
            ("scripts/install.cmd", expected_tuple),
            ("tools/suite/promptsuite/ops.py", f"MIN_PYTHON = {expected_tuple}"),
            ("tools/estimate/promptsuite_estimate/cli.py", f"MIN_PYTHON = {expected_tuple}"),
            ("tools/flightlog/promptsuite_flightlog/cli.py", f"MIN_PYTHON = {expected_tuple}"),
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn(needle, text, rel)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
