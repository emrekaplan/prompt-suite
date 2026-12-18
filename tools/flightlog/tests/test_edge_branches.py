"""Comprehensive edge-case and branch coverage tests for promptsuite_flightlog."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from promptsuite_flightlog import (
    anchor,
    anchor_push,
    bundle,
    cli,
    config,
    gitinfo,
    hook,
    install,
    launcher,
    ledger,
    redact,
    report,
)


class EdgeBranchTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "fl-home"
        self.claude_dir = self.root / "claude"
        self.copilot_dir = self.root / "copilot"
        self.shield_home = self.root / "shield-home"
        patcher = mock.patch.dict(
            os.environ,
            {
                "PROMPTSUITE_FLIGHTLOG_HOME": str(self.home),
                "PROMPTSUITE_SHIELD_HOME": str(self.shield_home),
                "CLAUDE_CONFIG_DIR": str(self.claude_dir),
                "COPILOT_HOME": str(self.copilot_dir),
            },
            clear=False,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run_cli(self, *args: str, stdin_text: str | None = None) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if stdin_text is not None:
                with mock.patch("sys.stdin", io.StringIO(stdin_text)):
                    rc = cli.main(list(args))
            else:
                rc = cli.main(list(args))
        return rc, out.getvalue(), err.getvalue()

    def test_anchor_and_push_edges(self) -> None:
        config.save_config({**config.DEFAULT_CONFIG, "anchor": "bad"})  # type: ignore[dict-item]
        self.assertEqual(anchor.anchor_config(), {})
        afile = self.root / "anc.jsonl"
        afile.write_text("\n\n", encoding="utf-8")
        self.assertIn("empty", anchor.read_anchors_checked(afile)[1][0])

        # sign_file non-zero and missing .sig
        t = self.root / "t.txt"
        t.write_text("hi", encoding="utf-8")
        k = self.root / "k"
        k.write_text("fake", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            anchor.sign_file(t, k, runner=mock.Mock(return_value=mock.Mock(returncode=1, stdout="", stderr="err")))
        with self.assertRaises(RuntimeError):
            anchor.sign_file(t, k, runner=mock.Mock(return_value=mock.Mock(returncode=0, stdout="", stderr="")))

        # _find_principal failure / empty
        s = self.root / "t.txt.sig"
        s.write_text("sig", encoding="utf-8")
        al = self.root / "al"
        al.write_text("a b", encoding="utf-8")
        self.assertIsNone(anchor._find_principal(s, al, runner=mock.Mock(side_effect=OSError("x"))))
        self.assertIsNone(anchor._find_principal(s, al, runner=mock.Mock(return_value=mock.Mock(returncode=1, stdout=""))))
        self.assertIsNone(anchor._find_principal(s, al, runner=mock.Mock(return_value=mock.Mock(returncode=0, stdout="\n  \n"))))
        self.assertFalse(anchor.verify_signature(t, s, al, runner=mock.Mock(return_value=mock.Mock(returncode=1, stdout="")))[0])
        self.assertFalse(anchor.verify_signature(t, s, al, identity="p", runner=mock.Mock(side_effect=OSError("x")))[0])
        self.assertIsInstance(anchor.ssh_keygen_available(), bool)

        # _git_publish OSError and write_anchor sign_file RuntimeError + empty ledger
        config.save_config({**config.DEFAULT_CONFIG, "anchor": {"file": str(afile)}})
        self.assertEqual(anchor.write_anchor(), (None, []))
        ledger.append_event(flight_id="f1", client="claude-code", kind="user_prompt", actor="user", payload={"prompt": "a"})
        with mock.patch("subprocess.Popen", side_effect=OSError("no proc")):
            anchor._git_publish("/tmp/r", {"seq": 1})
        with mock.patch("promptsuite_flightlog.anchor.sign_file", side_effect=RuntimeError("bad key")):
            anchor.write_anchor(push=False, cfg={**config.DEFAULT_CONFIG, "anchor": {"file": str(afile)}, "signing": {"ssh_key": str(k)}})

        # anchor_push OSError and _log OSError
        with mock.patch("subprocess.run", side_effect=OSError("no git")):
            self.assertEqual(anchor_push.run("/tmp", "a", "m", str(self.root / "e.log")), 1)
        with mock.patch("os.makedirs", side_effect=OSError("ro")):
            anchor_push._log(str(self.root / "sub" / "e.log"), "msg")

    def test_bundle_edges_and_corruption_branches(self) -> None:
        # read_shield_correlation on win32 & errors
        with mock.patch.object(bundle.sys, "platform", "win32"), mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD_HOME": "", "LOCALAPPDATA": str(self.root)}):
            self.assertEqual(bundle.read_shield_correlation(), [])
        self.shield_home.mkdir(parents=True)
        (self.shield_home / "events.jsonl").write_text("\n{\n[]\n" + json.dumps({"ts": "2026-01-01", "repo": "b"}) + "\n", encoding="utf-8")
        self.assertEqual(bundle.read_shield_correlation(repo="a"), [])
        self.assertEqual(bundle.read_shield_correlation(until="2020-01-01"), [])
        with mock.patch("pathlib.Path.read_text", side_effect=OSError("nope")):
            self.assertEqual(bundle.read_shield_correlation(), [])

        # _record_matches filters and pin tags
        ledger.append_event(flight_id="f1", client="claude-code", kind="user_prompt", actor="user", meta={"repo": "r1"}, payload={"prompt": "hi"}, ts="2026-01-02T00:00:00Z")
        ledger.pin_flight("f1", tag="ptag")
        matched, _, _ = bundle.select_events(tag="ptag", repo="r1", since="2026-01-01T00:00:00Z", until="2026-01-03T00:00:00Z")
        self.assertTrue(matched)
        self.assertEqual(bundle.select_events(until="2020-01-01T00:00:00Z")[0], [])
        self.assertEqual(bundle.select_events(since="2099-01-01T00:00:00Z")[0], [])
        self.assertEqual(bundle.select_events(repo="other")[0], [])

        # create_bundle signing errors
        with self.assertRaises(bundle.BundleError):
            bundle.create_bundle(self.root / "nosig.zip", last=True, sign=True)
        with mock.patch("promptsuite_flightlog.anchor.sign_file", side_effect=RuntimeError("sign fail")):
            with self.assertRaises(bundle.BundleError):
                bundle.create_bundle(self.root / "errsig.zip", last=True, sign=True, cfg={**config.DEFAULT_CONFIG, "signing": {"ssh_key": "/tmp/k"}})

        # verify_bundle error branches
        self.assertFalse(bundle.verify_bundle(self.root / "missing.zip")["ok"])
        z_bad = self.root / "bad.zip"
        z_bad.write_bytes(b"not a zip")
        self.assertFalse(bundle.verify_bundle(z_bad)["ok"])

        def _make_zip(name: str, files: dict[str, bytes | str]) -> Path:
            zp = self.root / name
            with zipfile.ZipFile(zp, "w") as zf:
                for k, v in files.items():
                    zf.writestr(k, v)
            return zp

        self.assertIn("missing manifest.json", bundle.verify_bundle(_make_zip("nom.zip", {"a.txt": b"1"}))["problems"][0])
        self.assertIn("invalid manifest.json", bundle.verify_bundle(_make_zip("badm.zip", {"manifest.json": b"{"}))["problems"][0])
        self.assertIn("missing files map", bundle.verify_bundle(_make_zip("nof.zip", {"manifest.json": b"{}"}))["problems"][0])
        self.assertIn("missing file", bundle.verify_bundle(_make_zip("missf.zip", {"manifest.json": json.dumps({"files": {"x.txt": "0"}}).encode()}))["problems"][0])

        # Too many members & too many bytes
        with mock.patch.object(bundle, "MAX_BUNDLE_MEMBERS", 1):
            self.assertFalse(bundle.verify_bundle(_make_zip("many.zip", {"a": b"1", "b": b"2"}))["ok"])
        with mock.patch.object(bundle, "MAX_BUNDLE_BYTES", 3):
            self.assertFalse(bundle.verify_bundle(_make_zip("big.zip", {"manifest.json": b"12345"}))["ok"])
        self.assertFalse(bundle.verify_bundle(_make_zip("abs.zip", {"C:\\evil": b"1"}))["ok"])
        self.assertFalse(bundle.verify_bundle(_make_zip("slash.zip", {"/etc/passwd": b"1"}))["ok"])
        with zipfile.ZipFile(self.root / "dir.zip", "w") as zf:
            zf.writestr("sub/", b"")
            zf.writestr("manifest.json", json.dumps({"files": {}}).encode())
        self.assertTrue(bundle.verify_bundle(self.root / "dir.zip")["ok"])

        # Build a valid bundle and mutate chain_proof / events / anchors / sig for verify_bundle checks
        good = self.root / "valid.zip"
        anchor.set_anchor(file=str(self.root / "a.jsonl"))
        anchor.write_anchor(push=False)
        bundle.create_bundle(good, last=True, mode="proof-only")
        with zipfile.ZipFile(good, "r") as zf:
            base_members = {i.filename: zf.read(i.filename) for i in zf.infolist()}

        def _check_mut(mut: dict[str, bytes], needle: str, **kw: object) -> None:
            m = dict(base_members)
            m.update(mut)
            manifest = json.loads(m["manifest.json"])
            for k in list(manifest["files"]):
                manifest["files"][k] = bundle._sha256_bytes(m[k])
            m["manifest.json"] = json.dumps(manifest).encode()
            zp = _make_zip(f"m-{abs(hash(needle))}.zip", m)
            res = bundle.verify_bundle(zp, **kw)  # type: ignore[arg-type]
            self.assertFalse(res["ok"], res)
            self.assertTrue(any(needle in p for p in res["problems"]), res["problems"])

        _check_mut({"chain_proof.jsonl": b"\n{bad\n"}, "chain_proof.jsonl:2: invalid JSON")
        _check_mut({"chain_proof.jsonl": b'{"seq":"bad"}\n'}, "malformed proof row")
        p1 = json.loads(base_members["chain_proof.jsonl"].decode().splitlines()[0])
        p2 = dict(p1, seq=3)
        _check_mut({"chain_proof.jsonl": (json.dumps(p1) + "\n" + json.dumps(p2) + "\n").encode()}, "non-contiguous seq")
        p2_bad_prev = dict(p1, seq=2, prev_hash="f" * 64)
        _check_mut({"chain_proof.jsonl": (json.dumps(p1) + "\n" + json.dumps(p2_bad_prev) + "\n").encode()}, "prev_hash link broken")
        p1_bad_ch = dict(p1, chain_hash="f" * 64)
        _check_mut({"chain_proof.jsonl": (json.dumps(p1_bad_ch) + "\n").encode()}, "chain_hash mismatch")

        _check_mut({"events.jsonl": b"\n{bad\n"}, "events.jsonl:2: invalid JSON")
        _check_mut({"events.jsonl": b'{"seq":"x"}\n'}, "missing seq")
        ev1 = json.loads(base_members["events.jsonl"].decode().splitlines()[0])
        _check_mut({"events.jsonl": (json.dumps({**ev1, "payload": {"x": 1}}) + "\n").encode()}, "non-null payload")
        _check_mut({"events.jsonl": (json.dumps({**ev1, "payload_omitted": False, "payload": {"x": 1}}) + "\n").encode()}, "payload_hash mismatch")
        _check_mut({"events.jsonl": (json.dumps({**ev1, "actor": "tamper"}) + "\n").encode()}, "event_hash mismatch")
        _check_mut({"events.jsonl": (json.dumps({**ev1, "chain_hash": "0" * 64}) + "\n").encode()}, "chain_hash mismatch")
        _check_mut({"events.jsonl": (json.dumps({**ev1, "seq": 999, "event_hash": ledger.compute_event_hash({**ev1, "seq": 999}), "chain_hash": ledger.compute_chain_hash(ev1["prev_hash"], ledger.compute_event_hash({**ev1, "seq": 999}))}) + "\n").encode()}, "does not match chain_proof.jsonl")

        _check_mut({"anchors.jsonl": b"\n{bad\n"}, "anchors.jsonl:2: invalid JSON")
        _check_mut({"anchors.jsonl": b'{"seq":999,"head":"abc"}\n'}, "does not match chain_proof.jsonl")

        # Signature present without signers & invalid signature
        m_sig = dict(base_members, **{"manifest.json.sig": b"fake-sig"})
        zp_sig = _make_zip("sig-nosigners.zip", m_sig)
        self.assertEqual(bundle.verify_bundle(zp_sig)["signature_status"], "unverified_no_signers")
        self.assertFalse(bundle.verify_bundle(zp_sig, require_signature=True)["ok"])
        al = self.root / "al2"
        al.write_text("pilot@e ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMockKey\n", encoding="utf-8")
        self.assertFalse(bundle.verify_bundle(zp_sig, allowed_signers=al)["ok"])

        # Disclosure errors
        with self.assertRaises(bundle.BundleError):
            bundle.disclose_event("99999")
        self.assertFalse(bundle.verify_disclosure(self.root / "missing.zip", self.root / "d.json")["ok"])
        bad_disc = self.root / "bad_disc.json"
        bad_disc.write_text("{", encoding="utf-8")
        self.assertFalse(bundle.verify_disclosure(good, bad_disc)["ok"])
        bad_disc.write_text("{}", encoding="utf-8")
        self.assertFalse(bundle.verify_disclosure(good, bad_disc)["ok"])
        bad_disc.write_text(json.dumps({"seq": 999, "event_id": "none", "payload": {}}), encoding="utf-8")
        self.assertFalse(bundle.verify_disclosure(good, bad_disc)["ok"])
        disc1 = bundle.disclose_event("1")
        disc1["event_hash"] = "0" * 64
        bad_disc.write_text(json.dumps(disc1), encoding="utf-8")
        self.assertFalse(bundle.verify_disclosure(good, bad_disc)["ok"])

    def test_report_gitinfo_redact_and_ledger_edges(self) -> None:
        # Report minimal preset, errors, failed verify
        ev = {
            "seq": 1, "ts": "2026-01-01T00:00:00Z", "flight_id": "f1", "client": "claude-code",
            "kind": "tool_error", "actor": "tool", "meta": {}, "chain_hash": "a" * 64,
            "payload": {"omitted_by_preset": True, "status": "error"},
        }
        md = report.render_markdown([ev], meta={"mode": "full"}, verify_result={"ok": False, "problems": ["broken"]})
        self.assertIn("[minimal-preset]", md)
        self.assertIn("Problem: broken", md)
        ht = report.render_html([ev], meta={"mode": "full"}, verify_result={"ok": False, "problems": ["broken"]})
        self.assertIn("Verification Failed", ht)

        # Redact short _truncate_utf8
        self.assertEqual(redact._truncate_utf8("abc", 10), ("abc", False))

        # Gitinfo OSError & unborn HEAD diff fallback
        with mock.patch("pathlib.Path.read_text", side_effect=OSError("no")):
            gitinfo._resolve_git_dir(self.root)
            gitinfo._read_ref_sha(self.root, "refs/heads/main")
        empty_repo = self.root / "empty-repo"
        empty_repo.mkdir()
        subprocess.run(["git", "-C", str(empty_repo), "init", "-q"], check=True)
        (empty_repo / "u.txt").write_text("hi\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(empty_repo), "add", "u.txt"], check=True)
        snap = gitinfo.git_checkpoint(str(empty_repo), include_diff=True)
        self.assertTrue(snap["dirty"])

        # Ledger edge cases
        self.assertIsNone(ledger._parse_iso("bad-ts"))
        self.assertEqual(ledger.load_records_by_seqs(set()), {})
        config.ensure_dirs()
        config.checkpoints_path().write_text("\n{\n{}\n", encoding="utf-8")
        self.assertEqual(ledger.read_checkpoints(), [])
        config.pins_path().write_text("[]", encoding="utf-8")
        self.assertEqual(ledger.load_pins(), {"flights": {}, "tags": {}})
        config.pins_path().write_text("{", encoding="utf-8")
        self.assertEqual(ledger.load_pins(), {"flights": {}, "tags": {}})

        seg1 = config.segments_dir() / "seg-000001.jsonl"
        seg1.write_text("\n{\n", encoding="utf-8")
        self.assertIsNone(ledger._tail_last_record(seg1))
        self.assertIsNone(ledger._tail_last_record(self.root / "missing.jsonl"))
        seg1.write_text("", encoding="utf-8")
        self.assertIsNone(ledger._segment_summary(seg1, set(), set())["first_seq"])
        seg1.unlink()

        # Checkpoints fallback when no segments remain
        ledger._append_checkpoint({"at": "2026-01-01T00:00:00Z", "pruned_from_seq": 1, "pruned_through_seq": 5, "prev_hash": ledger.GENESIS, "chain_hash": "b" * 64, "segments_removed": ["seg-000001.jsonl"]})
        self.assertEqual(ledger.ledger_head(), (5, "b" * 64))
        with mock.patch("promptsuite_flightlog.ledger.list_segments", return_value=[]):
            self.assertEqual(ledger.ledger_head(), (5, "b" * 64))
        config.checkpoints_path().unlink()

        # Auto-retention during append_event + verify_ledger corruptions
        cfg = {**config.DEFAULT_CONFIG, "enabled": True, "max_segment_bytes": 1024, "retention_max_mb": 1, "retention_max_days": 90}
        ledger.append_event(flight_id="f1", client="claude-code", kind="user_prompt", actor="user", payload={"prompt": "x" * 700}, cfg=cfg)
        ledger.append_event(flight_id="f1", client="claude-code", kind="user_prompt", actor="user", payload={"prompt": "y" * 700}, cfg=cfg)
        self.assertTrue(ledger.search_events("x", kind="user_prompt"))

        # Verify ledger malformed cases
        segs = ledger.list_segments()
        orig = segs[0].read_text(encoding="utf-8")
        for bad_line, err_key in (
            ("{", "invalid JSON"),
            ("{}", "missing required"),
            (json.dumps({k: 1 for k in ledger._REQUIRED_FIELDS} | {"seq": "bad"}), "invalid seq"),
            (json.dumps({k: 1 for k in ledger._REQUIRED_FIELDS} | {"seq": 1, "prev_hash": "wrong"}), "prev_hash mismatch"),
            (json.dumps({k: 1 for k in ledger._REQUIRED_FIELDS} | {"seq": 1, "prev_hash": ledger.GENESIS, "payload": "notdict"}), "missing payload"),
        ):
            segs[0].write_text("\n" + bad_line + "\n", encoding="utf-8")
            res = ledger.verify_ledger()
            self.assertTrue(any(err_key in p for p in res["problems"]), (err_key, res))
        segs[0].write_text(orig, encoding="utf-8")

        rec = json.loads(orig.splitlines()[0])
        rec["chain_hash"] = "0" * 64
        segs[0].write_text(json.dumps(rec) + "\n", encoding="utf-8")
        self.assertIn("chain_hash mismatch", ledger.verify_ledger()["problems"][0])
        segs[0].write_text(orig, encoding="utf-8")
        self.assertIn("malformed anchor", ledger.verify_ledger(anchors=[{"seq": "x"}])["problems"][0])
        self.assertIn("not found in log", ledger.verify_ledger(anchors=[{"seq": 0, "head": "a"}])["problems"][0])

    def test_hook_install_and_cli_edges(self) -> None:
        # Install edges: non-dict JSON, non-dict hooks, non-list event, partial uninstall preserving foreign hooks
        cpath = Path(install.claude_settings_path())
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text("[]", encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_claude()
        cpath.write_text('{"hooks":"bad"}', encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_claude()
        cpath.write_text('{"hooks":{"SessionStart":"bad"}}', encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_claude()
        cpath.write_text("", encoding="utf-8")
        self.assertFalse(install.uninstall_claude()[0])

        cppath = Path(install.copilot_hooks_path())
        cppath.parent.mkdir(parents=True, exist_ok=True)
        cppath.write_text("{bad", encoding="utf-8")
        self.assertTrue(install.hook_status()["copilot_cli"]["status"].startswith("error"))
        cppath.write_text('{"version":1,"hooks":{"sessionStart":"bad"}}', encoding="utf-8")
        with self.assertRaises(install.ApplyError):
            install.apply_copilot()
        cppath.unlink()

        # Mixed foreign + flightlog hook in same group and copilot hook file
        cpath.write_text(
            json.dumps({
                "hooks": {
                    "SessionStart": [
                        "stray",
                        {"hooks": [{"type": "command", "command": "keep"}, {"type": "command", "command": "python3", "args": ["-m", "promptsuite_flightlog", "hook", "claude"]}]},
                    ]
                }
            }),
            encoding="utf-8",
        )
        changed, _, _ = install.uninstall_claude()
        self.assertTrue(changed)
        cppath.write_text(
            json.dumps({
                "version": 1,
                "hooks": {
                    "sessionStart": [
                        {"type": "command", "exec": "keep-cp"},
                        {"type": "command", "exec": "python3", "args": ["-m", "promptsuite_flightlog", "hook", "copilot", "sessionStart"]},
                    ]
                },
            }),
            encoding="utf-8",
        )
        self.assertTrue(install.uninstall_copilot()[0])
        self.assertTrue(cppath.exists())

        # Hook edge cases: corrupt state.json, pending hash pruning, transcript edge lines, fail_closed Stop
        config.save_config({**config.DEFAULT_CONFIG, "enabled": True, "fail_closed": True})
        config.state_path().write_text("{", encoding="utf-8")
        self.assertEqual(hook._load_state()["pending_gap"], None)
        config.state_path().write_text("[]", encoding="utf-8")
        self.assertEqual(hook._load_state()["pending_gap"], None)
        st = {"transcript_offsets": {}, "pending_file_hashes": {f"k{i}": {"a": i} for i in range(210)}, "pending_gap": None}
        hook._save_state(st)
        self.assertEqual(len(hook._load_state()["pending_file_hashes"]), hook._MAX_PENDING_HASHES)

        self.assertEqual(hook._parse_copilot_args({"a": 1}), {"a": 1})
        self.assertEqual(hook._parse_copilot_args("badjson"), {"raw": "badjson"})
        self.assertEqual(hook._parse_copilot_args(123), {})

        tp = self.root / "t.jsonl"
        tp.write_text(
            "\n{\n[]\n"
            + json.dumps({"type": "user"}) + "\n"
            + json.dumps({"type": "assistant", "message": "bad"}) + "\n"
            + json.dumps({"type": "assistant", "message": {"model": "<synthetic>", "content": ["bad"]}}) + "\n",
            encoding="utf-8",
        )
        hook._consume_claude_transcript(str(tp), flight_id="f1", repo_meta={"repo": None, "branch": None}, cfg=config.load_config())
        # Same size -> early return; smaller file -> reset offset
        hook._consume_claude_transcript(str(tp), flight_id="f1", repo_meta={"repo": None, "branch": None}, cfg=config.load_config())
        tp.write_text("", encoding="utf-8")
        hook._consume_claude_transcript(str(tp), flight_id="f1", repo_meta={"repo": None, "branch": None}, cfg=config.load_config())

        self.assertEqual(hook._fail_closed_response("claude", "UserPromptSubmit")["decision"], "block")  # type: ignore[index]
        self.assertIsNone(hook._fail_closed_response("claude", "Stop"))
        self.assertIsNone(hook._fail_closed_response("other", "Stop"))
        self.assertEqual(hook.run_hook(["claude"], json.dumps({"prompt": "no event"})), 0)

        # CLI edge branches: empty help, json modes, doctor problems (loose modes, dead interp, oversize, missing ssh-keygen)
        self.assertEqual(self._run_cli()[0], 0)
        self.assertEqual(self._run_cli("flights")[0], 0)
        self.assertEqual(self._run_cli("files")[0], 0)
        self.assertEqual(self._run_cli("mark", "m", "--flight", "f1", "--json")[0], 0)
        self.assertEqual(self._run_cli("flights", "--json")[0], 0)
        self.assertEqual(self._run_cli("timeline", "last", "--json")[0], 0)
        self.assertEqual(self._run_cli("show", "last", "--json")[0], 0)
        self.assertEqual(self._run_cli("search", "nomatch")[0], 0)
        self.assertEqual(self._run_cli("search", "m", "--json")[0], 0)
        self.assertEqual(self._run_cli("files", "--json")[0], 0)
        self.assertEqual(self._run_cli("stats", "--json")[0], 0)
        self.assertEqual(self._run_cli("pin", "f1", "--json")[0], 0)
        self.assertEqual(self._run_cli("unpin", "f1", "--json")[0], 0)
        self.assertEqual(self._run_cli("anchor", "set")[0], 2)
        self.assertEqual(self._run_cli("anchor", "set", "--file", str(self.root / "a.jsonl"), "--json")[0], 0)
        self.assertEqual(self._run_cli("anchor", "--json")[0], 0)
        self.assertEqual(self._run_cli("anchor", "show", "--json")[0], 0)
        self.assertEqual(self._run_cli("anchor", "clear", "--json")[0], 0)
        self.assertEqual(self._run_cli("config", "show", "--json")[0], 0)
        self.assertEqual(self._run_cli("config", "signing", "--ssh-key", "/tmp/k", "--allowed-signers", "/tmp/al", "--json")[0], 0)
        self.assertEqual(self._run_cli("prune", "--json")[0], 0)
        self.assertEqual(self._run_cli("reindex", "--json")[0], 0)
        self.assertEqual(self._run_cli("bundle", "--flight", "nope")[0], 1)
        self.assertEqual(self._run_cli("disclose", "99999")[0], 1)
        self.assertEqual(self._run_cli("verify-bundle", str(self.root / "nope.zip"), "--json")[0], 1)
        self.assertEqual(self._run_cli("verify-disclosure", str(self.root / "nope.zip"), str(self.root / "n.json"), "--json")[0], 1)
        self.assertEqual(self._run_cli("report", "--flight", "nope")[0], 1)
        self.assertEqual(self._run_cli("hook", "claude", stdin_text="")[0], 0)

        # Doctor failure branches: loose perms, dead interpreter, disk > retention, missing ssh-keygen
        cpath.write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": [{"command": "/nonexistent/python", "args": ["-m", "promptsuite_flightlog"]}]}]}}), encoding="utf-8")
        cppath.write_text("{bad", encoding="utf-8")
        config.log_error("doc", "recent")
        os.chmod(self.home, 0o755)
        os.chmod(config.config_path(), 0o644)
        with mock.patch("promptsuite_flightlog.anchor.ssh_keygen_available", return_value=False), mock.patch.object(cli.sys, "version_info", (3, 13, 0)):
            self.assertEqual(self._run_cli("doctor")[0], 1)
        os.chmod(self.home, 0o700)
        os.chmod(config.config_path(), 0o600)

        # Uninstall purge aborted & ApplyError branches
        cpath.write_text("{}", encoding="utf-8")
        cppath.unlink()
        rc_ab, out_ab, _ = self._run_cli("uninstall", "--purge", stdin_text="NO\n")
        self.assertEqual(rc_ab, 0)
        self.assertIn("aborted", out_ab)
        cpath.write_text("{bad", encoding="utf-8")
        self.assertEqual(self._run_cli("uninstall")[0], 1)
        cpath.write_text("{}", encoding="utf-8")
        with mock.patch("promptsuite_flightlog.install.purge_data", side_effect=install.ApplyError("blocked")):
            self.assertEqual(self._run_cli("uninstall", "--purge", "--yes")[0], 1)

    def test_remaining_branches(self) -> None:
        # Empty ledger --info, anchor empty, timeline --kind empty
        self.assertEqual(self._run_cli("--info")[0], 0)
        self.assertEqual(self._run_cli("anchor")[0], 0)
        ledger.append_event(
            flight_id="f1",
            client="claude-code",
            kind="tool_post",
            actor="tool",
            payload={"tool_name": "Edit", "file_path": "a.py", "before_sha256": "111", "after_sha256": "222"},
        )
        self.assertEqual(self._run_cli("timeline", "f1", "--kind", "nonexistent")[0], 0)
        self.assertEqual(self._run_cli("files")[0], 0)

        # bundle --json, verify-bundle fail text, disclose --json, verify-disclosure fail text, report --include-shield
        bp = self.root / "b.zip"
        self.assertEqual(self._run_cli("bundle", "--last", "--json", "-o", str(bp))[0], 0)
        self.assertEqual(self._run_cli("verify-bundle", str(self.root / "missing.zip"))[0], 1)
        self.assertEqual(self._run_cli("disclose", "1", "--json")[0], 0)
        self.assertEqual(self._run_cli("verify-disclosure", str(self.root / "missing.zip"), str(self.root / "m.json"))[0], 1)
        self.assertEqual(self._run_cli("report", "--last", "--include-shield")[0], 0)

        # verify with broken anchor + broken segment -> doctor verify failed + retention size warning
        bad_anc = self.root / "bad-anc.jsonl"
        bad_anc.write_text("{bad\n", encoding="utf-8")
        anchor.set_anchor(file=str(bad_anc))
        self.assertEqual(self._run_cli("verify")[0], 1)
        with (
            mock.patch(
                "promptsuite_flightlog.ledger.verify_ledger",
                return_value={"ok": False, "events": 1, "problems": ["corrupt"]},
            ),
            mock.patch.object(cli.sys, "version_info", (3, 13, 0)),
        ):
            cfg = config.load_config()
            cfg["retention_max_mb"] = 1
            config.save_config(cfg)
            seg = ledger.list_segments()[0]
            orig_stat = seg.stat()
            fake_stat = os.stat_result(
                (
                    orig_stat.st_mode,
                    orig_stat.st_ino,
                    orig_stat.st_dev,
                    orig_stat.st_nlink,
                    orig_stat.st_uid,
                    orig_stat.st_gid,
                    2 * 1024 * 1024,
                    orig_stat.st_atime,
                    orig_stat.st_mtime,
                    orig_stat.st_ctime,
                )
            )
            real_path_stat = Path.stat

            def _wrapped_stat(p: Path, *, follow_symlinks: bool = True) -> os.stat_result:
                if p.name.startswith("seg-"):
                    return fake_stat
                return real_path_stat(p, follow_symlinks=follow_symlinks)

            with mock.patch("pathlib.Path.stat", _wrapped_stat):
                rc_doc, out_doc, _ = self._run_cli("doctor")
                self.assertEqual(rc_doc, 1)
                self.assertIn("corrupt", out_doc)

        # CLI host selection & no-op config flags
        self.assertEqual(self._run_cli("init", "--claude")[0], 0)
        self.assertEqual(self._run_cli("init", "--copilot")[0], 0)
        self.assertEqual(self._run_cli("init", "--claude", "--apply")[0], 0)
        self.assertEqual(self._run_cli("init", "--copilot", "--apply")[0], 0)
        self.assertEqual(self._run_cli("uninstall", "--claude")[0], 0)
        self.assertEqual(self._run_cli("uninstall", "--copilot")[0], 0)
        self.assertEqual(self._run_cli("config", "retention")[0], 0)
        self.assertEqual(self._run_cli("config", "signing")[0], 0)
        self.assertEqual(self._run_cli("stats")[0], 0)
        self.assertEqual(self._run_cli("mark", "unbound")[0], 0)

        # bundle shield correlation default linux path & since filter
        with mock.patch.dict(os.environ, {"PROMPTSUITE_SHIELD_HOME": "", "XDG_DATA_HOME": str(self.root / "xdg2")}):
            sh_dir = self.root / "xdg2" / "promptsuite-shield"
            sh_dir.mkdir(parents=True)
            (sh_dir / "events.jsonl").write_text(json.dumps({"ts": "2020-01-01", "repo": "r"}) + "\n", encoding="utf-8")
            self.assertEqual(bundle.read_shield_correlation(since="2025-01-01"), [])

        # install.py read OSError, non-existent/malformed copilot & claude uninstall, apply_copilot
        with mock.patch("builtins.open", side_effect=OSError("perm")):
            with self.assertRaises(install.ApplyError):
                install._read_json(str(self.root / "x.json"))
        self.assertFalse(install.uninstall_claude(str(self.root / "missing-claude.json"))[0])
        self.assertFalse(install.uninstall_copilot(str(self.root / "missing-cp.json"))[0])
        self.assertFalse(install._claude_has_event({"hooks": {"SessionStart": "bad"}}, "SessionStart"))
        self.assertFalse(install._claude_has_event({"hooks": {"SessionStart": ["bad"]}}, "SessionStart"))
        cpath2 = Path(install.claude_settings_path())
        cpath2.parent.mkdir(parents=True, exist_ok=True)
        cpath2.write_text(
            json.dumps({"hooks": {"SessionStart": "bad", "Stop": [{"hooks": [{"command": "other"}]}]}}),
            encoding="utf-8",
        )
        self.assertFalse(install.uninstall_claude()[0])
        self.assertEqual(install.copilot_missing_events(), list(install.COPILOT_EVENTS))
        cpp = Path(install.copilot_hooks_path())
        cpp.parent.mkdir(parents=True, exist_ok=True)
        cpp.write_text(json.dumps({"version": 1, "hooks": "bad"}), encoding="utf-8")
        self.assertEqual(install.copilot_missing_events(), list(install.COPILOT_EVENTS))
        self.assertFalse(install.uninstall_copilot()[0])
        cpp.write_text(json.dumps({"version": 1, "hooks": {"sessionStart": [{"exec": "other"}]}}), encoding="utf-8")
        self.assertTrue(install.apply_copilot()[0])
        cpp.write_text(json.dumps({"version": 1, "hooks": {"sessionStart": "bad"}}), encoding="utf-8")
        self.assertFalse(install.uninstall_copilot()[0])
        with mock.patch("promptsuite_flightlog.config.unsafe_purge_reason", return_value="blocked"):
            with self.assertRaises(install.ApplyError):
                install.purge_data()
        with mock.patch.dict(os.environ, {"PROMPTSUITE_FLIGHTLOG_HOME": str(self.root / "does-not-exist")}):
            self.assertFalse(install.purge_data())

        # anchor.py edges
        self.assertEqual(anchor.anchor_config({"anchor": "bad"}), {})
        self.assertEqual(anchor.set_anchor(git=str(self.root / "anc-git"))["git"], str(self.root / "anc-git"))
        anc_rows, anc_errs = anchor.all_configured_anchors(
            {"anchor": {"file": str(self.root / "missing-anchor.jsonl")}}
        )
        self.assertEqual((anc_rows, anc_errs), ([], []))

        # ledger edge lines: None ts, non-dict meta, empty tail segment, blank segment lines, prune dry_run
        self.assertIsNone(ledger._parse_iso(None))
        self.assertEqual(ledger._flight_tags_set({"meta": "bad"}), set())
        self.assertEqual(ledger._flight_tags_set({"meta": {"tags": "not-list"}}), set())
        zero_seg = self.root / "zero-seg.jsonl"
        zero_seg.write_text("", encoding="utf-8")
        self.assertIsNone(ledger._tail_last_record(zero_seg))
        blank_seg = self.root / "blank-seg.jsonl"
        blank_seg.write_text('\n{"seq": 1}\n', encoding="utf-8")
        self.assertEqual(ledger._read_segment_records(blank_seg), [{"seq": 1}])
        with mock.patch("pathlib.Path.read_text", side_effect=OSError("x")):
            self.assertEqual(ledger.read_checkpoints(), [])
        with mock.patch("sqlite3.connect", side_effect=sqlite3.Error("bad")):
            self.assertIsNone(ledger._open_ro_db(config.index_db_path()))
        # Prune when newest sealed segment at end is also unpinned (hits trailing `if cur_run: runs.append(cur_run)`)
        cfg2 = {
            **config.DEFAULT_CONFIG,
            "enabled": True,
            "max_segment_bytes": 500,
            "retention_max_mb": 0,
            "retention_max_days": 0,
        }
        old_ts = "2020-01-01T00:00:00Z"
        ledger.append_event(
            flight_id="p_end",
            client="claude-code",
            kind="user_prompt",
            actor="user",
            payload={"prompt": "a" * 300},
            ts=old_ts,
            cfg=cfg2,
        )
        ledger.append_event(
            flight_id="p_end2",
            client="claude-code",
            kind="user_prompt",
            actor="user",
            payload={"prompt": "b" * 300},
            ts=None,
            cfg=cfg2,
        )
        dry = ledger.prune_segments(max_mb=1, max_days=0, dry_run=True)
        self.assertTrue(dry["dry_run"])
        pruned = ledger.prune_segments(max_days=30, dry_run=False)
        self.assertTrue(pruned["removed_segments"])
        with mock.patch("pathlib.Path.read_text", side_effect=OSError("disk err")):
            self.assertIn("unreadable", ledger.verify_ledger()["problems"][0])

        # hook edge lines: missing transcript, valid assistant block with non-dict item, git_checkpoints=False
        hook._consume_claude_transcript(
            str(self.root / "no-t.jsonl"), flight_id="f1", repo_meta={"repo": None, "branch": None}, cfg=cfg2
        )
        tp2 = self.root / "t2.jsonl"
        tp2.write_text(
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "model": "claude-sonnet",
                        "content": ["not-a-dict", {"type": "text", "text": "ok"}],
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )
        hook._consume_claude_transcript(
            str(tp2), flight_id="f1", repo_meta={"repo": None, "branch": None}, cfg=cfg2
        )
        hook._record_git_checkpoint(
            flight_id="f1", client="claude-code", cwd=None, stage="s", cfg={**cfg2, "git_checkpoints": False}
        )
        with mock.patch("promptsuite_flightlog.hook.filelock.locked", side_effect=OSError("no lock")):
            hook._record_gap_marker("ctx", "detail")
        with (
            mock.patch("promptsuite_flightlog.hook._handle_event", side_effect=RuntimeError("boom")),
            mock.patch("sys.stdout.write", side_effect=OSError("broken pipe")),
        ):
            config.save_config({**config.DEFAULT_CONFIG, "enabled": True, "fail_closed": True})
            hook.run_hook(["claude"], json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "hi"}))

        # launcher non-str exec
        self.assertFalse(launcher._is_python(123))  # type: ignore[arg-type]

