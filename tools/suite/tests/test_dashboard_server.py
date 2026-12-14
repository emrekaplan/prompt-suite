"""Tests for prompt_suite.dashboard_server and `prompt-suite dashboard` CLI."""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import re
import socketserver
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from prompt_suite import cli, dashboard_server


class TestDashboardServer(unittest.TestCase):
    def _env(self, root: Path) -> dict[str, str]:
        return {
            "PROMPT_SUITE_HOME": str(root / "suite"),
            "PROMPT_TELEMETRY_HOME": str(root / "tel"),
            "PROMPT_COMPACT_HOME": str(root / "cmp"),
            "PROMPT_LIBRARY_HOME": str(root / "lib"),
            "CLAUDE_CONFIG_DIR": str(root / "claude"),
            "COPILOT_HOME": str(root / "copilot"),
        }

    def test_server_routes_security_headers_and_guards(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.dict(os.environ, self._env(root), clear=False), mock.patch("shutil.which", return_value=None):
                srv = dashboard_server.create_server(port=0, default_days=7, cwd=root)
                port = srv.server_port
                errors: list[BaseException] = []

                def client_suite() -> None:
                    try:
                        # 1. GET / returns HTML with per-request nonce and strict security headers
                        c1 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        c1.request("GET", "/", headers={"Host": f"127.0.0.1:{port}"})
                        r1 = c1.getresponse()
                        b1 = r1.read().decode("utf-8")
                        self.assertEqual(r1.status, 200)
                        self.assertEqual(r1.getheader("X-Frame-Options"), "DENY")
                        self.assertEqual(r1.getheader("X-Content-Type-Options"), "nosniff")
                        self.assertEqual(r1.getheader("Cross-Origin-Resource-Policy"), "same-origin")
                        self.assertEqual(r1.getheader("Cross-Origin-Opener-Policy"), "same-origin")
                        csp1 = r1.getheader("Content-Security-Policy") or ""
                        m1 = re.search(r"'nonce-([^']+)'", csp1)
                        self.assertIsNotNone(m1)
                        assert m1 is not None
                        self.assertIn(f'<script nonce="{m1.group(1)}">', b1)
                        c1.close()

                        # 2. Second GET / rotates CSP nonce
                        c2 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        c2.request("GET", "/", headers={"Host": f"localhost:{port}"})
                        r2 = c2.getresponse()
                        r2.read()
                        csp2 = r2.getheader("Content-Security-Policy") or ""
                        m2 = re.search(r"'nonce-([^']+)'", csp2)
                        self.assertIsNotNone(m2)
                        assert m2 is not None
                        self.assertNotEqual(m1.group(1), m2.group(1))
                        c2.close()

                        # 3. HEAD / returns 200 with empty body
                        ch = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        ch.request("HEAD", "/", headers={"Host": f"127.0.0.1:{port}"})
                        rh = ch.getresponse()
                        self.assertEqual(rh.status, 200)
                        self.assertEqual(rh.read(), b"")
                        ch.close()

                        # 4. GET /api/data (default days) + GET /api/data?days=30 + Sec-Fetch-Site allowed
                        ca0 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        ca0.request("GET", "/api/data", headers={"Host": f"127.0.0.1:{port}"})
                        ra0 = ca0.getresponse()
                        self.assertEqual(json.loads(ra0.read().decode("utf-8"))["default_days"], 7)
                        ca0.close()

                        ca = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        ca.request("GET", "/api/data?days=30", headers={"Host": f"127.0.0.1:{port}", "Sec-Fetch-Site": "same-origin"})
                        ra = ca.getresponse()
                        da = json.loads(ra.read().decode("utf-8"))
                        self.assertEqual(ra.status, 200)
                        self.assertEqual(da["default_days"], 30)
                        self.assertTrue(da["serve_mode"])
                        self.assertIn("Sec-Fetch-Site", ra.getheader("Vary") or "")
                        ca.close()

                        # 5-6. Bad days -> 400
                        for bad_q in ("/api/data?days=abc", "/api/data?days=999"):
                            cb = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                            cb.request("GET", bad_q, headers={"Host": f"127.0.0.1:{port}"})
                            rb = cb.getresponse()
                            rb.read()
                            self.assertEqual(rb.status, 400)
                            cb.close()

                        # 7. Cross-site Sec-Fetch-Site -> 403
                        cs = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        cs.request("GET", "/api/data", headers={"Host": f"127.0.0.1:{port}", "Sec-Fetch-Site": "cross-site"})
                        rs = cs.getresponse()
                        rs.read()
                        self.assertEqual(rs.status, 403)
                        cs.close()

                        # 8. Evil Host (DNS rebinding) -> 403
                        ce = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        ce.request("GET", "/", headers={"Host": "evil.example:8080"})
                        re_resp = ce.getresponse()
                        re_resp.read()
                        self.assertEqual(re_resp.status, 403)
                        ce.close()

                        # 9. Missing Host -> 403
                        cm_host = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        cm_host.putrequest("GET", "/", skip_host=True)
                        cm_host.endheaders()
                        rm_host = cm_host.getresponse()
                        rm_host.read()
                        self.assertEqual(rm_host.status, 403)
                        cm_host.close()

                        # 10. Unknown route -> 404
                        c4 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        c4.request("GET", "/nope", headers={"Host": f"127.0.0.1:{port}"})
                        r4 = c4.getresponse()
                        r4.read()
                        self.assertEqual(r4.status, 404)
                        c4.close()

                        # 11-14. Write HTTP methods -> 405 Method Not Allowed
                        for method in ("POST", "PUT", "DELETE", "PATCH"):
                            cm = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                            cm.request(method, "/api/data", body=b"{}", headers={"Host": f"127.0.0.1:{port}"})
                            rm = cm.getresponse()
                            rm.read()
                            self.assertEqual(rm.status, 405)
                            self.assertEqual(rm.getheader("Allow"), "GET, HEAD")
                            cm.close()
                    except BaseException as exc:
                        errors.append(exc)

                t = threading.Thread(target=client_suite, daemon=True)
                t.start()
                try:
                    with mock.patch.object(
                        srv,
                        "process_request",
                        side_effect=lambda req, addr: socketserver.TCPServer.process_request(srv, req, addr),
                    ):
                        for _ in range(15):
                            srv.handle_request()
                    t.join(timeout=5)
                finally:
                    srv.server_close()

                self.assertEqual(errors, [])
                self.assertFalse(dashboard_server._valid_host(None, port))

        with self.assertRaises(ValueError):
            dashboard_server.create_server(port=0, default_days=0)
        with self.assertRaises(ValueError):
            dashboard_server.create_server(port=70000, default_days=7)

    def test_serve_dashboard_and_cli_commands(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = self._env(root)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch("shutil.which", return_value=None):
                # CLI: dashboard --json
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc = cli.main(["dashboard", "--json", "--days", "14"])
                self.assertEqual(rc, 0)
                self.assertEqual(json.loads(out.getvalue())["default_days"], 14)

                # CLI: dashboard -o path --open
                target = root / "report.html"
                out, err = io.StringIO(), io.StringIO()
                with (
                    mock.patch("webbrowser.open") as mock_open,
                    contextlib.redirect_stdout(out),
                    contextlib.redirect_stderr(err),
                ):
                    rc = cli.main(["dashboard", "-o", str(target), "--open"])
                self.assertEqual(rc, 0)
                self.assertTrue(target.is_file())
                mock_open.assert_called_once()

                # CLI: invalid days -> 2
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc_bad = cli.main(["dashboard", "--days", "0"])
                self.assertEqual(rc_bad, 2)

                # CLI: dashboard --serve invalid port -> 1
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc_srv_err = cli.main(["dashboard", "--serve", "--port", "99999"])
                self.assertEqual(rc_srv_err, 1)

                # serve_dashboard handles KeyboardInterrupt & --open cleanly
                fake_srv = mock.Mock(server_port=8123)
                fake_srv.serve_forever.side_effect = KeyboardInterrupt
                with (
                    mock.patch("prompt_suite.dashboard_server.create_server", return_value=fake_srv),
                    mock.patch("webbrowser.open") as mock_open,
                    contextlib.redirect_stdout(io.StringIO()) as buf,
                ):
                    rc_srv = cli.main(["dashboard", "--serve", "--open"])
                    rc_srv2 = cli.main(["dashboard", "--serve"])
                self.assertEqual(rc_srv, 0)
                self.assertEqual(rc_srv2, 0)
                self.assertIn("http://127.0.0.1:8123/", buf.getvalue())
                mock_open.assert_called_once_with("http://127.0.0.1:8123/")
                self.assertEqual(fake_srv.server_close.call_count, 2)


class TestDashboardCspAndOrigin(unittest.TestCase):
    def _serve(self, root: Path) -> tuple[dashboard_server.SuiteHTTPServer, threading.Thread]:
        srv = dashboard_server.create_server(port=0, default_days=7, cwd=root)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        return srv, t

    def _get(self, port: int, path: str, headers: dict[str, str]) -> tuple[int, str, str]:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", path, headers=headers)
        r = c.getresponse()
        body = r.read().decode("utf-8")
        csp = r.getheader("Content-Security-Policy") or ""
        c.close()
        return r.status, body, csp

    def test_csp_has_no_unsafe_inline_and_page_has_no_inline_style(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = {k: str(root / k) for k in (
                "PROMPT_SUITE_HOME", "PROMPT_TELEMETRY_HOME", "PROMPT_COMPACT_HOME",
                "PROMPT_LIBRARY_HOME", "CLAUDE_CONFIG_DIR", "COPILOT_HOME")}
            with mock.patch.dict(os.environ, env), mock.patch("shutil.which", return_value=None):
                srv, t = self._serve(root)
                try:
                    port = srv.server_port
                    status, body, csp = self._get(port, "/", {"Host": f"127.0.0.1:{port}"})
                    self.assertEqual(status, 200)
                    self.assertNotIn("unsafe-inline", csp)
                    self.assertIn("style-src 'nonce-", csp)
                    nonce = re.search(r"style-src 'nonce-([^']+)'", csp)
                    assert nonce is not None
                    self.assertIn(f'<style nonce="{nonce.group(1)}">', body)
                    self.assertIsNone(re.search(r'\sstyle="', body))
                finally:
                    srv.shutdown()
                    srv.server_close()
                    t.join(timeout=5)

    def test_cross_origin_api_request_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = {k: str(root / k) for k in (
                "PROMPT_SUITE_HOME", "PROMPT_TELEMETRY_HOME", "PROMPT_COMPACT_HOME",
                "PROMPT_LIBRARY_HOME", "CLAUDE_CONFIG_DIR", "COPILOT_HOME")}
            with mock.patch.dict(os.environ, env), mock.patch("shutil.which", return_value=None):
                srv, t = self._serve(root)
                try:
                    port = srv.server_port
                    host = {"Host": f"127.0.0.1:{port}"}
                    evil = self._get(port, "/api/data", {**host, "Origin": "http://evil.example"})
                    self.assertEqual(evil[0], 403)
                    ok = self._get(port, "/api/data", {**host, "Origin": f"http://127.0.0.1:{port}"})
                    self.assertEqual(ok[0], 200)
                    absent = self._get(port, "/api/data", host)
                    self.assertEqual(absent[0], 200)
                    null = self._get(port, "/api/data", {**host, "Origin": "null"})
                    self.assertEqual(null[0], 403)
                finally:
                    srv.shutdown()
                    srv.server_close()
                    t.join(timeout=5)
