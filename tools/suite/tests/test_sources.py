"""Tests for prompt_suite.sources."""

from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import sys
import tarfile
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

from prompt_suite import paths, sources


def _make_bundle(bundle: Path, version: str = "1.8.0") -> None:
    bundle.mkdir(parents=True, exist_ok=True)
    for stem in ("prompt_telemetry", "prompt_compact", "prompt_library"):
        (bundle / f"{stem}-{version}-py3-none-any.whl").write_bytes(b"whl")
    c_dir = bundle / f"prompt-router-claude-{version}" / ".claude-plugin"
    c_dir.mkdir(parents=True)
    (c_dir / "plugin.json").write_text(json.dumps({"name": "prompt-router", "version": version}), encoding="utf-8")
    p_dir = bundle / f"prompt-router-copilot-{version}"
    p_dir.mkdir(parents=True)
    (p_dir / "plugin.json").write_text(json.dumps({"name": "prompt-router", "version": version}), encoding="utf-8")


def _make_repo(repo: Path, version: str = "1.3.0") -> None:
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "VERSION").write_text(f"{version}\n", encoding="utf-8")
    for mod in ("telemetry", "compact", "library"):
        (repo / "tools" / mod).mkdir(parents=True)
    r = repo / "tools" / "router"
    (r / ".claude-plugin").mkdir(parents=True)
    (r / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "prompt-router", "version": version}), encoding="utf-8")
    (r / "plugin.json").write_text(json.dumps({"name": "prompt-router", "version": version}), encoding="utf-8")
    for sub in ("agents", "skills", "strategies", "com.github.copilot"):
        (r / sub).mkdir(parents=True)
        (r / sub / "dummy.md").write_text("x", encoding="utf-8")
    (r / "calculation_details.md").write_text("calc", encoding="utf-8")
    (r / "settings.json").write_text("{}", encoding="utf-8")


class TestSources(unittest.TestCase):
    def test_resolve_repo_bundle_and_stage_router(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = {"PROMPT_SUITE_HOME": str(root / "suite")}
            repo = root / "repo"
            _make_repo(repo)
            bundle = root / "bundle"
            _make_bundle(bundle, "1.8.0")

            with mock.patch.dict(os.environ, env, clear=False):
                src_repo = sources.resolve_source(cwd=repo)
                self.assertEqual(src_repo.kind, "repo")
                self.assertEqual(src_repo.version, "1.3.0")
                src_repo_explicit = sources.resolve_source(from_arg=str(repo))
                self.assertEqual(src_repo_explicit.kind, "repo")

                dry = sources.stage_router(src_repo, dry_run=True)
                self.assertTrue(dry["dry_run"])
                self.assertFalse(paths.router_claude_dir().exists())

                staged = sources.stage_router(src_repo, dry_run=False)
                self.assertTrue(staged["staged"])
                self.assertTrue((paths.router_claude_dir() / ".claude-plugin" / "plugin.json").is_file())
                self.assertTrue((paths.router_copilot_dir() / "plugin.json").is_file())

                # Re-staging over existing directories & staging from bundle
                src_bundle = sources.resolve_source(from_arg=str(bundle))
                self.assertEqual(src_bundle.kind, "bundle")
                self.assertEqual(src_bundle.version, "1.8.0")
                staged2 = sources.stage_router(src_bundle, dry_run=False)
                self.assertTrue(staged2["staged"])
                self.assertIn("1.8.0", (paths.router_copilot_dir() / "plugin.json").read_text(encoding="utf-8"))

            # Pre-populated temp dirs during staging
            with mock.patch.dict(os.environ, env, clear=False):
                (paths.router_stage_dir() / ".tmp-claude").mkdir(parents=True, exist_ok=True)
                (paths.router_stage_dir() / ".tmp-copilot").mkdir(parents=True, exist_ok=True)
                sources.stage_router(src_bundle)

            empty = root / "empty"
            empty.mkdir()
            with self.assertRaises(sources.SourceError):
                sources.resolve_source(from_arg=str(empty))
            with self.assertRaises(sources.SourceError):
                sources.resolve_source(from_arg=str(root / "missing"))
            with self.assertRaises(sources.SourceError):
                sources.resolve_source(cwd=empty)

            # sdist fallback & version from wheel
            sdist_dir = root / "sdist"
            sdist_dir.mkdir()
            (sdist_dir / "prompt_telemetry-2.0.0.tar.gz").write_bytes(b"tar")
            resolved_sdist = sources.resolve_source(from_arg=str(sdist_dir))
            self.assertEqual(resolved_sdist.version, "2.0.0")

    def test_archive_extraction_and_security(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bundle_src = root / "prompt-suite-1.8.0"
            _make_bundle(bundle_src, "1.8.0")

            # Valid tar.gz and zip
            tgz = root / "prompt-suite-1.8.0.tar.gz"
            with tarfile.open(tgz, "w:gz") as tf:
                tf.add(bundle_src, arcname="prompt-suite-1.8.0")
            zfile = root / "prompt-suite-1.8.0.zip"
            with zipfile.ZipFile(zfile, "w") as zf:
                for p in bundle_src.rglob("*"):
                    if p.is_file():
                        zf.write(p, arcname=f"prompt-suite-1.8.0/{p.relative_to(bundle_src)}")

            with mock.patch.dict(os.environ, {"PROMPT_SUITE_HOME": str(root / "suite")}):
                res_tar = sources.resolve_source(from_arg=str(tgz))
                self.assertEqual(res_tar.version, "1.8.0")
                res_zip = sources.resolve_source(from_arg=str(zfile))
                self.assertEqual(res_zip.version, "1.8.0")
                # Re-extract over existing dest
                sources.extract_archive(tgz, root / "out_tgz")
                sources.extract_archive(tgz, root / "out_tgz")
                sources.extract_archive(zfile, root / "out_zip")
                sources.extract_archive(zfile, root / "out_zip")

            # Flat zip (no top-level wrapper dir)
            flat_zip = root / "flat.zip"
            with zipfile.ZipFile(flat_zip, "w") as zf:
                zf.writestr("a.txt", "hello")
            unwrapped = sources.extract_archive(flat_zip, root / "flat_out")
            self.assertEqual(unwrapped, root / "flat_out")

            # Unsafe zip traversal
            evil_zip = root / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../escape.txt", "boom")
            with self.assertRaises(sources.SourceError):
                sources.extract_archive(evil_zip, root / "x1")

            # Unsafe zip absolute / drive / symlink
            abs_zip = root / "abs.zip"
            with zipfile.ZipFile(abs_zip, "w") as zf:
                zf.writestr("/etc/passwd", "boom")
            with self.assertRaises(sources.SourceError):
                sources.extract_archive(abs_zip, root / "x2")

            drv_zip = root / "drv.zip"
            with zipfile.ZipFile(drv_zip, "w") as zf:
                zf.writestr("C:evil.txt", "boom")
            with self.assertRaises(sources.SourceError):
                sources.extract_archive(drv_zip, root / "x3")

            sym_zip = root / "sym.zip"
            with zipfile.ZipFile(sym_zip, "w") as zf:
                zi = zipfile.ZipInfo("link")
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, "/etc/passwd")
            with self.assertRaises(sources.SourceError):
                sources.extract_archive(sym_zip, root / "x4")

            # Unsafe tar symlink
            sym_tar = root / "sym.tar.gz"
            with tarfile.open(sym_tar, "w:gz") as tf:
                ti = tarfile.TarInfo("link")
                ti.type = tarfile.SYMTYPE
                ti.linkname = "/etc/passwd"
                tf.addfile(ti)
            with self.assertRaises(sources.SourceError):
                sources.extract_archive(sym_tar, root / "x5")

            # Unsupported extension
            bad_ext = root / "bad.bin"
            bad_ext.write_bytes(b"123")
            with self.assertRaises(sources.SourceError):
                sources.extract_archive(bad_ext, root / "x6")

    def test_github_and_https_download_with_sha256_verification(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bundle_src = root / "prompt-suite-1.8.0"
            _make_bundle(bundle_src, "1.8.0")
            tgz = root / "prompt-suite-1.8.0.tar.gz"
            with tarfile.open(tgz, "w:gz") as tf:
                tf.add(bundle_src, arcname="prompt-suite-1.8.0")
            tgz_bytes = tgz.read_bytes()
            digest = hashlib.sha256(tgz_bytes).hexdigest()
            sums = f"{digest}  prompt-suite-1.8.0.tar.gz\n".encode("utf-8")
            release_meta = json.dumps({
                "tag_name": "v1.8.0",
                "assets": [
                    {"name": "ignore.txt", "browser_download_url": "https://example.com/ignore.txt"},
                    "bad",
                    {"name": "prompt-suite-1.8.0.tar.gz", "browser_download_url": "https://example.com/bundle.tar.gz"},
                    {"name": "SHA256SUMS", "browser_download_url": "https://example.com/SHA256SUMS"},
                ],
            }).encode("utf-8")

            def fake_open_url(req, timeout=30):
                url = req.full_url
                if "releases/" in url:
                    return io.BytesIO(release_meta)
                if url.endswith("bundle.tar.gz"):
                    return io.BytesIO(tgz_bytes)
                if url.endswith("SHA256SUMS"):
                    return io.BytesIO(sums)
                raise AssertionError(f"unexpected URL {url}")

            env = {"PROMPT_SUITE_HOME": str(root / "suite")}
            with mock.patch.dict(os.environ, env, clear=False), mock.patch("prompt_suite.sources._open_url", side_effect=fake_open_url):
                src = sources.resolve_source(github_version="1.8.0", use_github=True)
                self.assertEqual(src.version, "1.8.0")
                src_latest = sources.resolve_source(use_github=True)
                self.assertEqual(src_latest.version, "1.8.0")
                src_https = sources.resolve_source(from_arg="https://example.com/bundle.tar.gz")
                self.assertEqual(src_https.version, "1.8.0")

            # Non-HTTPS URL rejected
            with self.assertRaises(sources.SourceError):
                sources.resolve_source(from_arg="http://example.com/bundle.tar.gz")

            # SHA-256 mismatch and missing entry
            with self.assertRaises(sources.SourceError):
                sources.verify_sha256sums(tgz, "badline\n" + "0" * 64 + "  prompt-suite-1.8.0.tar.gz\n")
            with self.assertRaises(sources.SourceError):
                sources.verify_sha256sums(tgz, f"{digest}  other.tar.gz\n")

            # Network/JSON error branches
            with mock.patch("prompt_suite.sources._open_url", side_effect=urllib.error.URLError("offline")):
                with self.assertRaises(sources.SourceError):
                    sources.resolve_source(use_github=True)
            with mock.patch("prompt_suite.sources._open_url", return_value=io.BytesIO(b"not json")):
                with self.assertRaises(sources.SourceError):
                    sources.resolve_source(use_github=True)
            with mock.patch("prompt_suite.sources._open_url", return_value=io.BytesIO(b"[]")):
                with self.assertRaises(sources.SourceError):
                    sources.resolve_source(use_github=True)
            with mock.patch("prompt_suite.sources._open_url", return_value=io.BytesIO(b'{"tag_name": "v1"}')):
                with self.assertRaises(sources.SourceError):
                    sources.resolve_source(use_github=True)
            with mock.patch("prompt_suite.sources._open_url", return_value=io.BytesIO(b'{"tag_name": "v1", "assets": []}')):
                with self.assertRaises(sources.SourceError):
                    sources.resolve_source(use_github=True)

    def test_ssrf_redirects_caps_corrupt_archives_and_cleanup(self) -> None:
        import urllib.request

        # Blocked hosts/schemes/IPs
        for bad_url in (
            "http://example.com/bundle.tar.gz",
            "https://localhost/bundle.tar.gz",
            "https://foo.localhost/bundle.tar.gz",
            "https://127.0.0.1/bundle.tar.gz",
            "https://10.0.0.1/bundle.tar.gz",
            "https://169.254.169.254/latest",
            "https://224.0.0.1/bundle.tar.gz",
            "https://[::1]/bundle.tar.gz",
            "https://",
        ):
            with self.subTest(bad_url=bad_url), self.assertRaises(sources.SourceError):
                sources._validate_https_url(bad_url)

        # Redirect handler blocks downgrade / loopback and allows HTTPS->HTTPS
        handler = sources._HttpsRedirectHandler()
        orig_req = urllib.request.Request("https://example.com/start")
        for redir in ("http://example.com/next", "https://127.0.0.1/next", "//192.168.1.1/next"):
            with self.assertRaises(sources.SourceError):
                handler.redirect_request(orig_req, io.BytesIO(), 302, "Found", {}, redir)
        ok_req = handler.redirect_request(orig_req, io.BytesIO(), 302, "Found", {}, "/v2/bundle.tar.gz")
        self.assertIsNotNone(ok_req)
        assert ok_req is not None
        self.assertEqual(ok_req.full_url, "https://example.com/v2/bundle.tar.gz")

        # _open_url builds opener cleanly
        fake_opener = mock.MagicMock()
        fake_opener.open.return_value = io.BytesIO(b"ok")
        with mock.patch("urllib.request.build_opener", return_value=fake_opener):
            self.assertEqual(sources._open_url(orig_req).read(), b"ok")

        # Download size cap
        with mock.patch("prompt_suite.sources._open_url", return_value=io.BytesIO(b"x" * 20)):
            with self.assertRaises(sources.SourceError):
                sources._fetch_bytes("https://example.com/big.tar.gz", max_bytes=10)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = {"PROMPT_SUITE_HOME": str(root / "suite")}
            with mock.patch.dict(os.environ, env, clear=False):
                # Invalid repo slug / version / URL filename
                with self.assertRaises(sources.SourceError):
                    sources._download_github_release(version=None, repo="../evil")
                with self.assertRaises(sources.SourceError):
                    sources._download_github_release(version="../../evil", repo=None)
                with self.assertRaises(sources.SourceError):
                    sources.resolve_source(from_arg="https://example.com/bad%20name.tar.gz")

                # Empty basename falls back to bundle.tar.gz and failed extract removes cached download
                with mock.patch("prompt_suite.sources._open_url", return_value=io.BytesIO(b"corrupt")):
                    with self.assertRaises(sources.SourceError):
                        sources.resolve_source(from_arg="https://example.com/")
                self.assertFalse((paths.cache_dir() / "downloads" / "bundle.tar.gz").exists())

                # Unsafe tag / asset name / failed sha256 cleanup
                bad_tag = json.dumps({"tag_name": "../../evil", "assets": []}).encode("utf-8")
                with mock.patch("prompt_suite.sources._open_url", return_value=io.BytesIO(bad_tag)):
                    with self.assertRaises(sources.SourceError):
                        sources._download_github_release(version="1.0.0", repo=None)

                bad_asset = json.dumps({
                    "tag_name": "v1.0.0",
                    "assets": [
                        {"name": "prompt-suite-../evil.tar.gz", "browser_download_url": "https://example.com/a"},
                        {"name": "SHA256SUMS", "browser_download_url": "https://example.com/s"},
                    ],
                }).encode("utf-8")
                with mock.patch("prompt_suite.sources._open_url", return_value=io.BytesIO(bad_asset)):
                    with self.assertRaises(sources.SourceError):
                        sources._download_github_release(version="1.0.0", repo=None)

                mismatch_meta = json.dumps({
                    "tag_name": "v1.0.0",
                    "assets": [
                        {"name": "prompt-suite-1.0.0.tar.gz", "browser_download_url": "https://example.com/a.tar.gz"},
                        {"name": "SHA256SUMS", "browser_download_url": "https://example.com/SHA256SUMS"},
                    ],
                }).encode("utf-8")

                def fake_mismatch(req, timeout=30):
                    if "releases/" in req.full_url:
                        return io.BytesIO(mismatch_meta)
                    if req.full_url.endswith("a.tar.gz"):
                        return io.BytesIO(b"tampered")
                    return io.BytesIO(("0" * 64 + "  prompt-suite-1.0.0.tar.gz\n").encode("utf-8"))

                with mock.patch("prompt_suite.sources._open_url", side_effect=fake_mismatch):
                    with self.assertRaises(sources.SourceError):
                        sources._download_github_release(version="1.0.0", repo=None)
                self.assertFalse((paths.cache_dir() / "github-v1.0.0" / "prompt-suite-1.0.0.tar.gz").exists())

            # Null byte, corrupt archives, member count & extract byte caps
            with self.assertRaises(sources.SourceError):
                sources._validate_rel_parts("a\x00b")

            corrupt_zip = root / "corrupt.zip"
            corrupt_zip.write_bytes(b"not a zip")
            with self.assertRaises(sources.SourceError):
                sources.extract_archive(corrupt_zip, root / "cz")

            corrupt_tar = root / "corrupt.tar.gz"
            corrupt_tar.write_bytes(b"not a tar")
            with self.assertRaises(sources.SourceError):
                sources.extract_archive(corrupt_tar, root / "ct")

            # Zip with directory entry + 3 files for count/size cap and containment tests
            cap_zip = root / "cap.zip"
            with zipfile.ZipFile(cap_zip, "w") as zf:
                zf.writestr("sub/", "")
                zf.writestr("sub/a.txt", "x" * 20)
                zf.writestr("sub/b.txt", "y" * 20)
            sources.extract_archive(cap_zip, root / "ok_zip")
            with mock.patch.object(sources, "MAX_ARCHIVE_MEMBERS", 2):
                with self.assertRaises(sources.SourceError):
                    sources.extract_archive(cap_zip, root / "z_cnt")
            with mock.patch.object(sources, "MAX_EXTRACT_BYTES", 10):
                with self.assertRaises(sources.SourceError):
                    sources.extract_archive(cap_zip, root / "z_sz")
            with mock.patch.object(Path, "is_relative_to", return_value=False):
                with self.assertRaises(sources.SourceError):
                    sources.extract_archive(cap_zip, root / "z_rel")

            # Tar count, size, negative member size, and containment checks
            cap_tar = root / "cap.tar.gz"
            with tarfile.open(cap_tar, "w:gz") as tf:
                for fname in ("a.txt", "b.txt", "c.txt"):
                    payload = b"z" * 20
                    ti = tarfile.TarInfo(name=fname)
                    ti.size = len(payload)
                    tf.addfile(ti, io.BytesIO(payload))
            with mock.patch.object(sources, "MAX_ARCHIVE_MEMBERS", 2):
                with self.assertRaises(sources.SourceError):
                    sources.extract_archive(cap_tar, root / "t_cnt")
            with mock.patch.object(sources, "MAX_EXTRACT_BYTES", 25):
                with self.assertRaises(sources.SourceError):
                    sources.extract_archive(cap_tar, root / "t_sz")
            neg_member = tarfile.TarInfo(name="neg.txt")
            neg_member.size = -1
            with mock.patch.object(tarfile.TarFile, "getmembers", return_value=[neg_member]):
                with self.assertRaises(sources.SourceError):
                    sources.extract_archive(cap_tar, root / "t_neg")
            with mock.patch.object(Path, "is_relative_to", return_value=False):
                with self.assertRaises(sources.SourceError):
                    sources.extract_archive(cap_tar, root / "t_rel")

    def test_installer_detection_and_commands(self) -> None:
        with mock.patch("shutil.which", return_value="/usr/bin/uv"):
            self.assertEqual(sources.detect_installer("auto"), "uv")
            self.assertEqual(sources.detect_installer("uv"), "uv")
            self.assertEqual(sources.detect_installer("pip"), "pip")
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(sources.detect_installer("auto"), "pip")
            with self.assertRaises(sources.SourceError):
                sources.detect_installer("uv")

        p = Path("/tmp/pkg.whl")
        py = sys.executable
        # Install into the running interpreter (no `uv tool`/pipx: those create exe launchers).
        self.assertEqual(
            sources.build_install_cmd("uv", p, force=True), ["uv", "pip", "install", "--python", py, "--reinstall", str(p)]
        )
        with mock.patch.object(sources, "_in_virtualenv", return_value=True):
            self.assertEqual(sources.build_install_cmd("pip", p, force=False), [py, "-m", "pip", "install", str(p)])
            self.assertEqual(
                sources.build_install_cmd("pip", p, force=True), [py, "-m", "pip", "install", "--force-reinstall", str(p)]
            )
        with mock.patch.object(sources, "_in_virtualenv", return_value=False):
            self.assertEqual(sources.build_install_cmd("pip", p), [py, "-m", "pip", "install", "--user", str(p)])
        self.assertEqual(
            sources.build_uninstall_cmd("uv", "prompt-compact"), ["uv", "pip", "uninstall", "--python", py, "prompt-compact"]
        )
        self.assertEqual(sources.build_uninstall_cmd("pip", "prompt-compact"), [py, "-m", "pip", "uninstall", "-y", "prompt-compact"])
        cmd = sources.build_install_cmd("uv", p)
        self.assertEqual(cmd[:3], ["uv", "pip", "install"])  # never `uv tool install`
        self.assertNotIn("pipx", cmd)

    def test_pipx_is_never_used(self) -> None:
        p = Path("/tmp/prompt_compact-1.8.0-py3-none-any.whl")
        with mock.patch.object(sources.shutil, "which", return_value="/usr/bin/pipx"):
            self.assertNotIn("pipx", sources.build_install_cmd("pip", p, force=True)[0])
            self.assertNotIn("pipx", sources.build_uninstall_cmd("pip", "prompt-compact")[0])
