"""Self-tests for the PR gate harness: prove each check fails closed on a bad PR."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CI = Path(__file__).resolve().parents[1]
REPO = CI.parents[1]


def run(cmd: list[str], cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          env={**{k: v for k, v in os.environ.items() if k != "GATE_METRICS_FILE"}, "PYTHONPATH": str(CI), **env})


class TempRepo(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        for c in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.com"],
                  ["config", "user.name", "t"], ["config", "commit.gpgsign", "false"]):
            self.git(*c)
        self.write("README.md", "base\n")
        self.commit("base")
        self.base = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("checkout", "-q", "-b", "pr")

    def git(self, *args: str) -> subprocess.CompletedProcess[str]:
        r = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def write(self, rel: str, text: str) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def commit(self, msg: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)

    def script(self, name: str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return run([sys.executable, str(CI / name), *args], self.root, **env)


class EscapeHatchAudit(TempRepo):
    HATCH = "x = 1  # " + "no" + "qa\n"

    def test_new_suppression_blocks(self) -> None:
        self.write("a.py", self.HATCH)
        self.commit("pr")
        r = self.script("escape_hatch_audit.py", "--base", self.base)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("py-inline-suppression", r.stdout)

    def test_allowlisted_fingerprint_passes(self) -> None:
        self.write("a.py", self.HATCH)
        self.commit("pr")
        out = self.script("escape_hatch_audit.py", "--base", self.base).stdout
        fp = out.split('fingerprint="')[1].split('"')[0]
        self.write(".ci/suppressions-allowlist.toml", f'[[entry]]\nfingerprint = "{fp}"\n')
        self.commit("approve")
        self.assertEqual(self.script("escape_hatch_audit.py", "--base", self.base).returncode, 0)

    def test_preexisting_code_is_ignored(self) -> None:
        self.write("a.py", "ok = 1\n")
        self.commit("pr")
        self.assertEqual(self.script("escape_hatch_audit.py", "--base", self.base).returncode, 0)

    def test_skipped_test_and_js_skip_block(self) -> None:
        self.write("t.py", "@unittest." + "skip('x')\ndef f(): pass\n")
        self.write("t.mjs", "it." + "skip('x', () => {});\n")
        self.commit("pr")
        r = self.script("escape_hatch_audit.py", "--base", self.base)
        self.assertEqual(r.returncode, 1)
        self.assertIn("py-test-skip", r.stdout)
        self.assertIn("js-test-skip", r.stdout)

    def test_bad_allowlist_fails_closed(self) -> None:
        self.write(".ci/suppressions-allowlist.toml", "not = [valid\n")
        self.commit("pr")
        self.assertEqual(self.script("escape_hatch_audit.py", "--base", self.base).returncode, 2)


class NewDependencies(TempRepo):
    def pyproject(self, deps: str) -> None:
        self.write("tools/x/pyproject.toml", f'[project]\nname="x"\nversion="1"\ndependencies=[{deps}]\n')

    def test_typosquat_blocks_until_approved(self) -> None:
        self.pyproject("")
        self.commit("base2")
        base = self.git("rev-parse", "HEAD").stdout.strip()
        self.pyproject('"reqeusts>=2"')
        self.commit("pr")
        r = self.script("check_new_dependencies.py", "--base", base)
        self.assertEqual(r.returncode, 1)
        self.assertIn("reqeusts", r.stdout)
        self.write(".ci/approved-dependencies.toml", '[[python]]\nname = "Reqeusts"\n')
        self.commit("approve")
        self.assertEqual(self.script("check_new_dependencies.py", "--base", base).returncode, 0)

    def test_unparseable_requirement_fails_closed(self) -> None:
        self.pyproject('"=="')
        self.commit("pr")
        self.assertEqual(self.script("check_new_dependencies.py", "--base", self.base).returncode, 2)


class Secrets(TempRepo):
    def setUp(self) -> None:
        super().setUp()
        self.shield = REPO / "tools" / "shield"

    def test_fake_aws_key_blocks(self) -> None:
        (self.root / "tools").mkdir()
        self.write("a.txt", "key = AKIA" + "IOSFODNN7EXAMPLE\n")
        self.commit("pr")
        r = self.script_in_repo()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", r.stdout)

    def script_in_repo(self) -> subprocess.CompletedProcess[str]:
        # promptsuite_shield is resolved via PYTHONPATH=tools/shield relative to cwd: symlink it in
        (self.root / "tools" / "shield").symlink_to(self.shield, target_is_directory=True)
        return self.script("secrets_scan.py", "--base", self.base)

    def test_clean_pr_passes(self) -> None:
        (self.root / "tools").mkdir()
        self.write("a.txt", "hello world\n")
        self.commit("pr")
        r = self.script_in_repo(); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_fixture_paths_are_skipped(self) -> None:
        (self.root / "tools").mkdir()
        self.write(".ci/secrets-allowed-paths.txt", "fixtures/\n")
        self.write("fixtures/a.txt", "key = AKIA" + "IOSFODNN7EXAMPLE\n")
        self.commit("pr")
        r = self.script_in_repo(); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class WorkflowPins(TempRepo):
    def test_unpinned_action_blocks(self) -> None:
        self.write(".github/workflows/w.yml", "steps:\n  - uses: actions/checkout@v4\n")
        self.assertEqual(self.script("check_workflow_pins.py").returncode, 1)

    def test_pinned_and_local_pass(self) -> None:
        sha = "a" * 40
        self.write(".github/workflows/w.yml", f"steps:\n  - uses: actions/checkout@{sha} # v4\n  - uses: ./.github/workflows/x.yml\n")
        self.assertEqual(self.script("check_workflow_pins.py").returncode, 0)


class Placeholders(TempRepo):
    def test_placeholder_blocks(self) -> None:
        self.write(".ci/x.toml", "sha = '<" + "sha256>'\n")
        self.commit("pr")
        self.assertEqual(self.script("check_placeholders.py").returncode, 1)


class Evidence(TempRepo):
    def bundle(self, expected: str, *records: dict[str, object]) -> subprocess.CompletedProcess[str]:
        ev = self.root / "ev"
        ev.mkdir(exist_ok=True)
        for rec in records:
            (ev / f"check-{rec['name']}.json").write_text(json.dumps(rec), encoding="utf-8")
        (self.root / "exp.txt").write_text(expected, encoding="utf-8")
        return self.script("evidence_bundle.py", "--dir", "ev", "--expected", "exp.txt", "--out", "out")

    @staticmethod
    def rec(name: str, status: str = "PASS", sha: str = "s1") -> dict[str, object]:
        return {"name": name, "status": status, "exit_code": 0 if status == "PASS" else 1, "head_sha": sha}

    def test_all_pass(self) -> None:
        self.assertEqual(self.bundle("a\nb\n", self.rec("a"), self.rec("b")).returncode, 0)
        data = json.loads((self.root / "out" / "evidence.json").read_text())
        self.assertEqual(len(data["evidence_digest_sha256"]), 64)

    def test_missing_check_fails(self) -> None:
        r = self.bundle("a\nb\n", self.rec("a"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISSING evidence: b", r.stdout)

    def test_failed_check_fails(self) -> None:
        self.assertEqual(self.bundle("a\n", self.rec("a", "FAIL")).returncode, 1)

    def test_mixed_commits_fail(self) -> None:
        self.assertEqual(self.bundle("a\nb\n", self.rec("a"), self.rec("b", sha="s2")).returncode, 1)

    def test_empty_expected_list_fails(self) -> None:
        self.assertEqual(self.bundle("# nothing\n", self.rec("a")).returncode, 1)


class RunCheck(TempRepo):
    def run_check(self, timeout: str, *cmd: str) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
        r = self.script("run_check.py", "--name", "t", "--timeout", timeout, "--", *cmd, EVIDENCE_DIR=str(self.root / "e"))
        return r, json.loads((self.root / "e" / "check-t.json").read_text())

    def test_pass_fail_timeout_and_missing_command(self) -> None:
        r, rec = self.run_check("10", sys.executable, "-c", "pass")
        self.assertEqual((r.returncode, rec["status"]), (0, "PASS"))
        r, rec = self.run_check("10", sys.executable, "-c", "raise SystemExit(3)")
        self.assertEqual((r.returncode, rec["status"]), (3, "FAIL"))
        r, rec = self.run_check("1", sys.executable, "-c", "import time; time.sleep(30)")
        self.assertEqual((r.returncode, rec["timed_out"]), (124, True))
        r, rec = self.run_check("5", "definitely-not-a-command")
        self.assertEqual((r.returncode, rec["status"]), (127, "FAIL"))


if __name__ == "__main__":
    unittest.main()


class ConfigLocation(unittest.TestCase):
    """CI points GATE_CONFIG at the base commit's .ci folder; the allowlists must follow it."""

    def _module_path(self, module: str, attr: str, config: str | None) -> str:
        env = {**os.environ, "PYTHONPATH": str(CI)}
        env.pop("GATE_CONFIG", None)
        if config is not None:
            env["GATE_CONFIG"] = config
        out = subprocess.run([sys.executable, "-c", f"import {module} as m; print(m.{attr})"],
                             cwd=CI, capture_output=True, text=True, env=env, check=True)
        return out.stdout.strip()

    def test_allowlists_follow_gate_config(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            got = self._module_path("check_new_dependencies", "APPROVALS", str(base))
            self.assertEqual(Path(got), base / "approved-dependencies.toml")
            got = self._module_path("secrets_scan", "ALLOWED", str(base))
            self.assertEqual(Path(got), base / "secrets-allowed-paths.txt")

    def test_defaults_to_local_config_folder(self) -> None:
        self.assertEqual(Path(self._module_path("check_new_dependencies", "APPROVALS", None)),
                         Path(".ci/approved-dependencies.toml"))
