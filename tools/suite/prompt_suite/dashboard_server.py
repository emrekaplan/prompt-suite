"""Strictly read-only loopback HTTP server (`127.0.0.1`) for live PromptSuite dashboard."""

from __future__ import annotations

import json
import secrets
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import dashboard_data, dashboard_html


def _valid_origin(origin_header: str | None, server_port: int) -> bool:
    """Accept a missing Origin (same-origin GET) or one of our own loopback origins."""
    if origin_header is None:
        return True
    return origin_header.strip().lower() in {
        f"http://127.0.0.1:{server_port}",
        f"http://localhost:{server_port}",
    }


def _valid_host(host_header: str | None, server_port: int) -> bool:
    if not host_header:
        return False
    norm = host_header.strip().lower()
    return norm in {f"127.0.0.1:{server_port}", f"localhost:{server_port}"}


class SuiteHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer bound to 127.0.0.1 holding read-only dashboard defaults."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        *,
        default_days: int = 7,
        cwd: str | Path | None = None,
    ) -> None:
        self.default_days = default_days
        self.cwd = cwd
        super().__init__(server_address, DashboardHandler)


class DashboardHandler(BaseHTTPRequestHandler):
    """Read-only HTTP request handler enforcing Host, Sec-Fetch-Site, and CSP nonces."""

    server: SuiteHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_common_headers(self, *, csp: str | None = None, vary_fetch: bool = False) -> None:
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), geolocation=(), microphone=()")
        self.send_header("Cache-Control", "no-store")
        if csp:
            self.send_header("Content-Security-Policy", csp)
        if vary_fetch:
            self.send_header("Vary", "Sec-Fetch-Dest, Sec-Fetch-Mode, Sec-Fetch-Site")

    def _write_response(
        self,
        status: int,
        content_type: str,
        body: bytes,
        *,
        head_only: bool = False,
        csp: str | None = None,
        vary_fetch: bool = False,
        allow: str | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if allow:
            self.send_header("Allow", allow)
        self._send_common_headers(csp=csp, vary_fetch=vary_fetch)
        self.end_headers()
        if not head_only and body:
            self.wfile.write(body)

    def _handle_read(self, *, head_only: bool) -> None:
        if not _valid_host(self.headers.get("Host"), self.server.server_port):
            self._write_response(
                403,
                "application/json; charset=utf-8",
                b'{"error":"forbidden host"}',
                head_only=head_only,
            )
            return

        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/":
            nonce = secrets.token_urlsafe(16)
            payload = dashboard_data.collect_dashboard_payload(
                days=self.server.default_days, cwd=self.server.cwd
            )
            body = dashboard_html.render_html(payload, serve_mode=True, nonce=nonce).encode("utf-8")
            csp = (
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                "img-src data:; connect-src 'self'; object-src 'none'; base-uri 'none'; "
                "frame-ancestors 'none'"
            )
            self._write_response(
                200, "text/html; charset=utf-8", body, head_only=head_only, csp=csp
            )
            return

        if parsed.path == "/api/data":
            sec_site = self.headers.get("Sec-Fetch-Site")
            cross_site = bool(sec_site) and (sec_site or "").strip().lower() not in {"same-origin", "none"}
            if cross_site or not _valid_origin(self.headers.get("Origin"), self.server.server_port):
                self._write_response(
                    403,
                    "application/json; charset=utf-8",
                    b'{"error":"cross-site request blocked"}',
                    head_only=head_only,
                    vary_fetch=True,
                )
                return

            qs = urllib.parse.parse_qs(parsed.query)
            days = self.server.default_days
            if "days" in qs:
                try:
                    days = int(qs["days"][0])
                except ValueError:
                    days = 0
                if days < 1 or days > 365:
                    self._write_response(
                        400,
                        "application/json; charset=utf-8",
                        b'{"error":"days must be an integer between 1 and 365"}',
                        head_only=head_only,
                        vary_fetch=True,
                    )
                    return

            payload = dashboard_data.collect_dashboard_payload(days=days, cwd=self.server.cwd)
            body = json.dumps({**payload, "serve_mode": True}).encode("utf-8")
            self._write_response(
                200, "application/json; charset=utf-8", body, head_only=head_only, vary_fetch=True
            )
            return

        self._write_response(
            404, "application/json; charset=utf-8", b'{"error":"not found"}', head_only=head_only
        )

    def _method_not_allowed(self) -> None:
        self._write_response(
            405,
            "application/json; charset=utf-8",
            b'{"error":"method not allowed (read-only server)"}',
            allow="GET, HEAD",
        )

    def do_GET(self) -> None:
        self._handle_read(head_only=False)

    def do_HEAD(self) -> None:
        self._handle_read(head_only=True)

    def do_POST(self) -> None:
        self._method_not_allowed()

    def do_PUT(self) -> None:
        self._method_not_allowed()

    def do_DELETE(self) -> None:
        self._method_not_allowed()

    def do_PATCH(self) -> None:
        self._method_not_allowed()


def create_server(
    port: int = 0,
    *,
    default_days: int = 7,
    cwd: str | Path | None = None,
) -> SuiteHTTPServer:
    """Create a read-only SuiteHTTPServer bound strictly to 127.0.0.1."""
    if default_days < 1 or default_days > 365:
        raise ValueError("days must be between 1 and 365")
    if port < 0 or port > 65535:
        raise ValueError("port must be between 0 and 65535")
    return SuiteHTTPServer(("127.0.0.1", port), default_days=default_days, cwd=cwd)


def serve_dashboard(
    *,
    port: int = 0,
    days: int = 7,
    open_browser: bool = False,
    cwd: str | Path | None = None,
) -> int:
    """Start the read-only local dashboard server on 127.0.0.1 until Ctrl+C."""
    server = create_server(port=port, default_days=days, cwd=cwd)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"PromptSuite Dashboard listening on {url} (read-only; Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
