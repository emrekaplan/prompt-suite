"""Phase 2 hardening: pinned, validated IPs and remote sdist rejection (F-02)."""

from __future__ import annotations

import io
import ipaddress
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from promptsuite import sources

PUBLIC = "93.184.216.34"
PUBLIC_V6 = "2606:4700:4700::1111"


def _conn(host: str, context: mock.MagicMock | None = None) -> sources._PinnedHTTPSConnection:
    return sources._PinnedHTTPSConnection(host, port=443, context=context or mock.MagicMock())


class PinnedConnectionTests(unittest.TestCase):
    def test_hostname_connects_to_validated_ip_with_original_server_name(self) -> None:
        ctx = mock.MagicMock()
        conn = _conn("example.com", ctx)
        with (
            mock.patch("promptsuite.sources._resolve_host_ips", return_value=[ipaddress.ip_address(PUBLIC)]),
            mock.patch("socket.create_connection") as create,
        ):
            conn.connect()
        create.assert_called_once()
        self.assertEqual(create.call_args.args[0], (PUBLIC, 443))
        ctx.wrap_socket.assert_called_once_with(create.return_value, server_hostname="example.com")
        self.assertIs(conn.sock, ctx.wrap_socket.return_value)

    def test_ipv4_literal_is_used_directly(self) -> None:
        ctx = mock.MagicMock()
        conn = _conn(PUBLIC, ctx)
        with mock.patch("promptsuite.sources._resolve_host_ips") as resolve, mock.patch("socket.create_connection") as create:
            conn.connect()
        resolve.assert_not_called()
        self.assertEqual(create.call_args.args[0], (PUBLIC, 443))

    def test_ipv6_literal_with_brackets_is_accepted(self) -> None:
        ctx = mock.MagicMock()
        conn = _conn(f"[{PUBLIC_V6}]", ctx)
        with mock.patch("socket.create_connection") as create:
            conn.connect()
        self.assertEqual(create.call_args.args[0], (PUBLIC_V6, 443))
        ctx.wrap_socket.assert_called_once()

    def test_fallback_to_next_ip_after_first_connect_failure(self) -> None:
        ctx = mock.MagicMock()
        conn = _conn("example.com", ctx)
        ips = [ipaddress.ip_address(PUBLIC), ipaddress.ip_address("93.184.216.35")]
        with (
            mock.patch("promptsuite.sources._resolve_host_ips", return_value=ips),
            mock.patch("socket.create_connection", side_effect=[OSError("refused"), mock.MagicMock()]) as create,
        ):
            conn.connect()
        self.assertEqual(create.call_args_list[1].args[0], ("93.184.216.35", 443))

    def test_all_connect_failures_reraise_last_error(self) -> None:
        conn = _conn("example.com")
        with (
            mock.patch("promptsuite.sources._resolve_host_ips", return_value=[ipaddress.ip_address(PUBLIC)]),
            mock.patch("socket.create_connection", side_effect=OSError("unreachable")),
        ):
            with self.assertRaises(OSError):
                conn.connect()

    def test_private_dns_answers_are_rejected(self) -> None:
        for answer in (["127.0.0.1"], ["169.254.169.254"], [PUBLIC, "10.0.0.5"]):
            with self.subTest(answer=answer):
                conn = _conn("evil.example")
                ips = [ipaddress.ip_address(a) for a in answer]
                with (
                    mock.patch("promptsuite.sources._resolve_host_ips", return_value=ips),
                    mock.patch("socket.create_connection") as create,
                ):
                    with self.assertRaises(sources.SourceError):
                        conn.connect()
                create.assert_not_called()

    def test_private_and_localhost_literals_are_rejected(self) -> None:
        for host in ("127.0.0.1", "169.254.169.254", "localhost", "api.localhost", "0x7f.1"):
            with self.subTest(host=host):
                with mock.patch("socket.create_connection") as create:
                    with self.assertRaises(sources.SourceError):
                        _conn(host).connect()
                create.assert_not_called()


class ProxyAndHandlerTests(unittest.TestCase):
    def test_handler_uses_pinned_connection_class(self) -> None:
        handler = sources._PinnedHTTPSHandler()
        req = mock.MagicMock()
        with mock.patch.object(handler, "do_open", return_value="resp") as do_open:
            self.assertEqual(handler.https_open(req), "resp")
        self.assertIs(do_open.call_args.args[0], sources._PinnedHTTPSConnection)

    def test_open_url_pins_without_proxy(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch("urllib.request.build_opener") as build:
            sources._open_url(mock.MagicMock())
        self.assertIn(sources._PinnedHTTPSHandler, build.call_args.args)

    def test_open_url_skips_pin_when_https_proxy_set(self) -> None:
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://proxy.example:3128"}, clear=True), mock.patch(
            "urllib.request.build_opener"
        ) as build:
            sources._open_url(mock.MagicMock())
        self.assertNotIn(sources._PinnedHTTPSHandler, build.call_args.args)


class RemoteSdistTests(unittest.TestCase):
    def _sdist_only(self, root: Path) -> Path:
        bundle = root / "bundle"
        bundle.mkdir()
        (bundle / "promptsuite_telemetry-2.0.0.tar.gz").write_bytes(b"tar")
        return bundle

    def test_remote_bundle_with_only_sdists_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bundle = self._sdist_only(Path(td))
            with self.assertRaises(sources.SourceError) as ctx:
                sources._resolve_bundle(bundle, allow_sdist=False)
            self.assertIn("contains no PromptSuite wheels", str(ctx.exception))

    def test_local_sdist_bundle_still_resolves(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bundle = self._sdist_only(Path(td))
            resolved = sources._resolve_bundle(bundle)
            self.assertIn("telemetry", resolved.wheels)

    def test_remote_bundle_with_wheel_resolves_without_sdist(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bundle = Path(td) / "bundle"
            bundle.mkdir()
            (bundle / "promptsuite_telemetry-2.0.0-py3-none-any.whl").write_bytes(b"whl")
            self.assertIn("telemetry", sources._resolve_bundle(bundle, allow_sdist=False).wheels)


class WarningTests(unittest.TestCase):
    def test_custom_repo_env_emits_warning(self) -> None:
        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"PROMPTSUITE_REPO": "someone/fork"}, clear=False),
            mock.patch("sys.stderr", err),
            mock.patch("promptsuite.sources._open_url", side_effect=urllib.error.URLError("offline")),
        ):
            with self.assertRaises(sources.SourceError):
                sources._download_github_release(version=None, repo=None)
        self.assertIn("non-default repository someone/fork", err.getvalue())

    def test_default_repo_env_is_silent(self) -> None:
        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"PROMPTSUITE_REPO": sources.DEFAULT_REPO}, clear=False),
            mock.patch("sys.stderr", err),
            mock.patch("promptsuite.sources._open_url", side_effect=urllib.error.URLError("offline")),
        ):
            with self.assertRaises(sources.SourceError):
                sources._download_github_release(version=None, repo=None)
        self.assertNotIn("non-default", err.getvalue())


if __name__ == "__main__":
    unittest.main()
