"""Tests for prompt_suite.ops, prompt_suite.cli, and module entrypoint."""

from __future__ import annotations

import contextlib
import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _helpers import which_patch

from prompt_suite import __version__, cli, ops


def _make_bundle(bundle: Path, version: str = __version__) -> None:
    bundle.mkdir(parents=True, exist_ok=True)
    for stem in ("prompt_telemetry", "prompt_compact", "prompt_library", "prompt_shield", "prompt_estimate"):
        (bundle / f"{stem}-{version}-py3-none-any.whl").write_bytes(b"whl")
    c_dir = bundle / f"prompt-router-claude-{version}" / ".claude-plugin"
    c_dir.mkdir(parents=True)
    (c_dir / "plugin.json").write_text(json.dumps({"name": "prompt-router", "version": version}), encoding="utf-8")
    p_dir = bundle / f"prompt-router-copilot-{version}"
    p_dir.mkdir(parents=True)
    (p_dir / "plugin.json").write_text(json.dumps({"name": "prompt-router", "version": version}), encoding="utf-8")


class TestOpsAndCLI(unittest.TestCase):
    def setUp(self) -> None:
        # The host's PATH/sandbox must not add warnings to doctor counts (see test_sandbox.py).
        quiet = {"enabled": None, "interpreter": "", "interpreter_readable": True, "missing_dirs": [], "warnings": []}
        patcher = mock.patch.object(ops.sandbox, "sandbox_report", return_value=quiet)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(argv)
        return (rc, out.getvalue(), err.getvalue())

    def test_top_level_flags_and_entrypoint(self) -> None:
        for flag in ("--version", "-V"):
            rc, out, _ = self._run_cli([flag])
            self.assertEqual(rc, 0)
            self.assertIn(__version__, out)

        rc, out, _ = self._run_cli([])
        self.assertEqual(rc, 0)
        self.assertIn("prompt-suite", out)

        with (
            mock.patch.object(sys, "argv", ["prompt-suite", "--version"]),
            contextlib.redirect_stdout(io.StringIO()) as buf,
            self.assertRaises(SystemExit) as cm,
        ):
            runpy.run_module("prompt_suite", run_name="__main__")
        self.assertEqual(cm.exception.code, 0)
        self.assertIn(__version__, buf.getvalue())

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bundle = root / "bundle"
            _make_bundle(bundle)
            with (
                mock.patch.dict(os.environ, {"PROMPT_SUITE_HOME": str(root / "suite")}, clear=False),
                mock.patch("prompt_suite.paths.detect_local_source", return_value=("bundle", bundle)),
            ):
                rc_info, out_info, _ = self._run_cli(["--info"])
                self.assertEqual(rc_info, 0)
                self.assertIn("local source: bundle", out_info)
                rc_j, out_j, _ = self._run_cli(["--info", "--json"])
                self.assertEqual(rc_j, 0)
                self.assertEqual(json.loads(out_j)["local_source"]["kind"], "bundle")

        rc_bad, _, err_bad = self._run_cli(["status", "--only", "unknown"])
        self.assertEqual(rc_bad, 2)
        self.assertIn("unknown tool", err_bad)

    def test_install_upgrade_init_toggle_status_doctor(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bundle = root / "bundle"
            _make_bundle(bundle)
            env = {
                "PROMPT_SUITE_HOME": str(root / "suite"),
                "PROMPT_TELEMETRY_HOME": str(root / "tel"),
                "PROMPT_COMPACT_HOME": str(root / "cmp"),
                "PROMPT_LIBRARY_HOME": str(root / "lib"),
                "CLAUDE_CONFIG_DIR": str(root / "claude"),
                "COPILOT_HOME": str(root / "copilot"),
            }

            with mock.patch.dict(os.environ, env, clear=False):
                # Empty tools
                rc0, d0 = ops.run_install([])
                self.assertEqual(rc0, 0)
                self.assertIn("warnings", d0)

                # Source error via CLI
                rc_err, _, err_s = self._run_cli(["install", "--from", str(root / "missing")])
                self.assertEqual(rc_err, 1)
                self.assertIn("not found", err_s)

                # Dry-run install
                with which_patch(return_value="/bin/uv"):
                    rc_dry, out_dry, _ = self._run_cli(["install", "--from", str(bundle), "--dry-run"])
                    self.assertEqual(rc_dry, 0)
                    self.assertIn("[dry-run]", out_dry)

                # Full install with copilot + partial wheel missing error branch
                calls: list[list[str]] = []

                def fake_run(cmd, **_kwargs):
                    calls.append(cmd)
                    return mock.Mock(returncode=0, stdout="ok\n", stderr="")

                with which_patch(return_value="/bin/tool"), mock.patch("subprocess.run", side_effect=fake_run):
                    rc_inst, out_inst, _ = self._run_cli(["install", "--from", str(bundle)])
                    self.assertEqual(rc_inst, 0)
                    self.assertIn("staged", out_inst)
                    self.assertTrue(any("copilot" in c[0] for c in calls))

                    # Upgrade --apply with copilot detected
                    with mock.patch("prompt_suite.registry.inspect_router", return_value={"hosts": {"copilot_cli": {"detected": True}}}):
                        rc_upg, out_upg, _ = self._run_cli(["upgrade", "--from", str(bundle), "--apply"])
                        self.assertEqual(rc_upg, 0)
                        self.assertIn("refreshed telemetry", out_upg)

                    # Upgrade without --apply
                    rc_upg2, out_upg2, _ = self._run_cli(["upgrade", "--from", str(bundle)])
                    self.assertEqual(rc_upg2, 0)
                    self.assertIn("Next: prompt-suite init --apply", out_upg2)

                    # Init dry-run & --apply
                    rc_i1, out_i1, _ = self._run_cli(["init", "--claude"])
                    self.assertEqual(rc_i1, 0)
                    self.assertIn("Dry run", out_i1)
                    rc_i2, out_i2, _ = self._run_cli(["init", "--apply", "--prune", "--target", "project", "--copilot"])
                    self.assertEqual(rc_i2, 0)
                    self.assertIn("Applied", out_i2)

                    # Toggle on / off with --guard
                    rc_on, out_on, _ = self._run_cli(["on", "--guard", "--max-tokens", "1200"])
                    self.assertEqual(rc_on, 0)
                    self.assertIn("guard: on", out_on)
                    rc_off, out_off, _ = self._run_cli(["off", "--guard"])
                    self.assertEqual(rc_off, 0)
                    self.assertIn("prompt-suite off", out_off)
                    rc_bad_mt, _, _ = self._run_cli(["on", "--max-tokens", "0"])
                    self.assertEqual(rc_bad_mt, 2)

                # Status and doctor (all versions match)
                with (
                    which_patch(return_value="/bin/tool"),
                    mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout=f"x {__version__}\n", stderr="")),
                ):
                    rc_st, out_st, _ = self._run_cli(["status"])
                    self.assertEqual(rc_st, 0)
                    self.assertIn("router", out_st)
                    rc_doc, out_doc, _ = self._run_cli(["doctor", "--strict"])
                    self.assertEqual(rc_doc, 0)
                    self.assertIn("[OK] telemetry", out_doc)

    def test_failure_paths_partial_sources_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            partial_bundle = root / "partial"
            partial_bundle.mkdir()
            (partial_bundle / "prompt_telemetry-1.8.0-py3-none-any.whl").write_bytes(b"w")
            env = {
                "PROMPT_SUITE_HOME": str(root / "suite"),
                "PROMPT_TELEMETRY_HOME": str(root / "tel"),
                "PROMPT_COMPACT_HOME": str(root / "cmp"),
                "PROMPT_LIBRARY_HOME": str(root / "lib"),
                "CLAUDE_CONFIG_DIR": str(root / "claude"),
                "COPILOT_HOME": str(root / "copilot"),
            }
            with mock.patch.dict(os.environ, env, clear=False):
                # Missing wheel for compact + subprocess failure for telemetry
                with (
                    which_patch(return_value="/bin/uv"),
                    mock.patch("subprocess.run", side_effect=OSError("no exec")),
                ):
                    rc, _, err = self._run_cli(["install", "--from", str(partial_bundle), "--only", "telemetry,compact"])
                    self.assertEqual(rc, 1)
                    self.assertIn("not found", err)
                    self.assertIn("no exec", err)

                # Upgrade propagates source error
                rc_uerr, d_uerr = ops.run_upgrade(["telemetry"], from_arg=str(root / "nope"))
                self.assertEqual(rc_uerr, 1)
                self.assertIn("error", d_uerr)

                # Upgrade --apply skips failed tool and fails if refresh fails
                with (
                    which_patch(return_value="/bin/tool"),
                    mock.patch("subprocess.run", side_effect=[
                        mock.Mock(returncode=1, stdout="", stderr="inst err"),
                        mock.Mock(returncode=0, stdout="", stderr=""),
                        mock.Mock(returncode=1, stdout="", stderr="init err"),
                    ]),
                ):
                    rc_uf, _ = ops.run_upgrade(["telemetry", "compact"], from_arg=str(partial_bundle), apply=True)
                    self.assertEqual(rc_uf, 1)

                # Init & toggle when CLIs missing or failing
                with which_patch(return_value=None):
                    rc_im, out_im, err_im = self._run_cli(["init", "--only", "telemetry"])
                    self.assertEqual(rc_im, 1)
                    self.assertIn("missing", out_im)
                    self.assertIn("not installed", err_im)

                    rc_tm, _, err_tm = self._run_cli(["on", "--only", "telemetry"])
                    self.assertEqual(rc_tm, 1)
                    self.assertIn("not installed", err_tm)

                with (
                    which_patch(return_value="/bin/tool"),
                    mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="", stderr="hook fail")),
                ):
                    rc_if, _, err_if = self._run_cli(["init", "--apply", "--only", "telemetry"])
                    self.assertEqual(rc_if, 1)
                    self.assertIn("hook fail", err_if)

                    rc_tf, _ = ops.run_toggle(["compact"], enable=True, guard=True)
                    self.assertEqual(rc_tf, 1)

                # Doctor strict missing vs non-strict warning vs version mismatch & issues
                (root / "tel").mkdir(parents=True, exist_ok=True)
                (root / "tel" / "config.json").write_text("{bad", encoding="utf-8")
                with which_patch(return_value=None):
                    rc_ds, out_ds, _ = self._run_cli(["doctor", "--strict"])
                    self.assertEqual(rc_ds, 1)
                    self.assertIn("[FAIL] router", out_ds)
                (root / "tel" / "config.json").write_text("{}", encoding="utf-8")
                with (
                    which_patch(return_value="/bin/tool"),
                    mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="9.9.9", stderr="")),
                ):
                    rc_dm, out_dm, _ = self._run_cli(["doctor", "--only", "telemetry"])
                    self.assertEqual(rc_dm, 1)
                    self.assertIn("warning:", out_dm)
                with (
                    which_patch(return_value=None),
                    mock.patch("prompt_suite.registry.inspect_router", return_value={"installed": True, "version": "9.9.9", "issues": []}),
                ):
                    rc_dw, d_dw = ops.run_doctor(["router", "telemetry"], strict=False)
                    self.assertEqual(rc_dw, 0)
                    self.assertEqual(len(d_dw["warnings"]), 2)

                # Uninstall: purge aborted when not confirmed
                (root / "suite" / "router" / "claude").mkdir(parents=True, exist_ok=True)
                (root / "suite" / "cache").mkdir(parents=True, exist_ok=True)

                with which_patch(return_value=None):
                    rc_un_abort, out_abort, _ = self._run_cli(["uninstall", "--purge"])
                    self.assertEqual(rc_un_abort, 0)
                    self.assertIn("Purge not confirmed", out_abort)
                    self.assertIn("not installed", out_abort)

                # Uninstall via confirm_fn + TTY input + keep_packages + copilot + failures
                with (
                    which_patch(return_value="/bin/tool"),
                    mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout="", stderr="")),
                    mock.patch("prompt_suite.registry.inspect_router", return_value={"hosts": {"copilot_cli": {"detected": True}}}),
                ):
                    rc_keep, out_keep, _ = self._run_cli(["uninstall", "--keep-packages", "--only", "telemetry,router"])
                    self.assertEqual(rc_keep, 0)
                    self.assertIn("package=kept", out_keep)

                    with mock.patch("sys.stdin.isatty", return_value=True), mock.patch("builtins.input", return_value="DELETE"):
                        rc_tty, d_tty = ops.run_uninstall(["telemetry"], purge=True)
                        self.assertEqual(rc_tty, 0)
                        self.assertTrue(d_tty["purge_confirmed"])

                    with mock.patch("sys.stdin.isatty", return_value=True), mock.patch("builtins.input", side_effect=EOFError):
                        rc_eof, d_eof = ops.run_uninstall(["telemetry"], purge=True)
                        self.assertEqual(rc_eof, 0)
                        self.assertTrue(d_eof["purge_aborted"])

                    rc_fn, d_fn = ops.run_uninstall(["telemetry"], purge=True, confirm_fn=lambda _: "DELETE")
                    self.assertEqual(rc_fn, 0)
                    self.assertTrue(d_fn["suite_purged"])

                # Uninstall package failure & missing uv error
                with (
                    which_patch(return_value="/bin/tool"),
                    mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="", stderr="fail")),
                ):
                    rc_ufail, _ = ops.run_uninstall(["telemetry"], installer="pip")
                    self.assertEqual(rc_ufail, 1)

                with (
                    which_patch(side_effect=lambda c: None if c == "uv" else "/bin/tool"),
                    mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout="", stderr="")),
                ):
                    rc_nouv, _ = ops.run_uninstall(["telemetry"], installer="uv")
                    self.assertEqual(rc_nouv, 1)

    def test_status_json_and_library_formats(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = {
                "PROMPT_SUITE_HOME": str(root / "suite"),
                "PROMPT_TELEMETRY_HOME": str(root / "tel"),
                "PROMPT_COMPACT_HOME": str(root / "cmp"),
                "PROMPT_LIBRARY_HOME": str(root / "lib"),
                "CLAUDE_CONFIG_DIR": str(root / "claude"),
                "COPILOT_HOME": str(root / "copilot"),
            }
            with mock.patch.dict(os.environ, env, clear=False), which_patch(return_value=None):
                rc, out, _ = self._run_cli(["status", "--json"])
                self.assertEqual(rc, 0)
                parsed = json.loads(out)
                self.assertIn("library", parsed["tools"])
                with mock.patch("prompt_suite.registry.inspect_router", return_value={
                    "installed": True,
                    "version": "1.8.0",
                    "staged": {"claude": {"staged": True, "path": "/c"}, "copilot": {"staged": False, "path": "/p"}},
                    "hosts": {"claude_code": {"detected": False}, "copilot_cli": {"detected": False}},
                    "routed_prompts": 5,
                    "issues": [],
                }):
                    rc_t, out_t, _ = self._run_cli(["status", "--only", "router"])
                    self.assertEqual(rc_t, 0)
                    self.assertIn("routed=5", out_t)

                # Non-strict doctor missing tools emits warnings and returns 0
                rc_ns, d_ns = ops.run_doctor(["router", "telemetry"], strict=False)
                self.assertEqual(rc_ns, 0)
                self.assertEqual(len(d_ns["warnings"]), 2)

                # Uninstall --purge --yes confirms purge immediately
                rc_py, d_py = ops.run_uninstall(["telemetry"], purge=True, yes=True)
                self.assertEqual(rc_py, 0)
                self.assertTrue(d_py["purge_confirmed"])

                # utf8_stdio reconfigures non-UTF8 streams cleanly
                fake_stream = mock.Mock(encoding="latin-1")
                with mock.patch.object(sys, "stdout", fake_stream), mock.patch.object(sys, "stdin", fake_stream), mock.patch.object(sys, "stderr", fake_stream):
                    cli.utf8_stdio()
                fake_stream.reconfigure.assert_called()
