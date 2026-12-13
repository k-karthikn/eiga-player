"""Browser fallback without bundling a browser.

HTML/embed pages are handed to the OS browser. Direct media and HLS URLs are
served through a loopback proxy with a minimal HTML player page, so the source's
headers, referer and cookies still reach the media server.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

import httpx

from .browser_page import hls_script, render_player_page, rewrite_hls
from .models import PlayRequest


def open_page(request: PlayRequest) -> bool:
    """Open an embed/stream page in the default browser."""
    try:
        opened = webbrowser.open(request.url)
    except (OSError, webbrowser.Error):
        opened = False
    if opened:
        print("[eiga-player] Opened the stream page in your browser.")
        return True
    print("[eiga-player] No browser opened. Copy this URL instead:", file=sys.stderr)
    print(request.url)
    return False


def _write(handler: BaseHTTPRequestHandler, data: bytes) -> bool:
    """Write to the local client; a closed connection is not a proxy error."""
    try:
        handler.wfile.write(data)
        return True
    except OSError:
        return False


class BrowserPlayer:
    """Loopback proxy plus a tiny HTML player, opened in the system browser."""

    # A browser tab cannot tell us it closed, so the page pings while it is open.
    # This is how long a silent tab is tolerated before playback ends.
    IDLE_SECONDS = 15.0
    PING_INTERVAL = 2.0

    def __init__(self, request: PlayRequest):
        self.request = request
        self.secret = secrets.token_hex(24)
        self.page_token = secrets.token_hex(24)
        self.target = request.url
        self._last_seen = time.monotonic()
        self._stopped = threading.Event()

    def touch(self) -> None:
        """Record that the player page is still open."""
        self._last_seen = time.monotonic()

    def token(self, url: str) -> str:
        digest = hmac.new(self.secret.encode("utf-8"), url.encode("utf-8"),
                          hashlib.sha256).hexdigest()
        return digest[:24]

    def valid(self, url: str, token: str) -> bool:
        return bool(url and token) and hmac.compare_digest(token, self.token(url))

    def proxy_url(self, url: str) -> str:
        return f"/media?u={quote(url, safe='')}&t={self.token(url)}"

    def player_html(self, media_url: str) -> str:
        return render_player_page(self.request.title, media_url,
                                  ping_url=f"/ping?t={self.page_token}")

    def _watch_idle(self, server: ThreadingHTTPServer) -> None:
        """Stop serving once the browser tab has been quiet for too long."""
        while not self._stopped.wait(self.PING_INTERVAL):
            if time.monotonic() - self._last_seen > self.IDLE_SECONDS:
                server.shutdown()
                return

    def _send(self, handler: BaseHTTPRequestHandler, status: int,
              content_type: str, body: bytes) -> None:
        try:
            handler.send_response(status)
            handler.send_header("Content-Type", content_type)
            handler.send_header("Content-Length", str(len(body)))
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("Access-Control-Allow-Origin", "*")
            handler.end_headers()
            _write(handler, body)
        except OSError:
            pass

    def _proxy(self, handler: BaseHTTPRequestHandler, target: str,
               head: bool = False) -> None:
        headers = dict(self.request.header_dict)
        requested_range = handler.headers.get("Range")
        if requested_range:
            headers["Range"] = requested_range
        responded = False
        try:
            with httpx.Client(follow_redirects=True,
                              timeout=httpx.Timeout(30.0, connect=10.0)) as client:
                with client.stream("GET", target, headers=headers) as response:
                    content_type = response.headers.get("content-type", "video/mp4")
                    content_type = content_type.split(";", 1)[0]
                    final = str(response.url)
                    is_hls = ("mpegurl" in content_type.lower()
                              or urlsplit(final).path.lower().endswith(".m3u8"))
                    handler.send_response(response.status_code)
                    responded = True
                    if is_hls:
                        body = response.read().decode("utf-8", errors="replace")
                        body = rewrite_hls(body, final, self.proxy_url)
                        payload = body.encode("utf-8")
                        handler.send_header("Content-Type", "application/vnd.apple.mpegurl")
                        handler.send_header("Content-Length", str(len(payload)))
                    else:
                        handler.send_header("Content-Type", content_type)
                        length = response.headers.get("content-length")
                        if length:
                            handler.send_header("Content-Length", length)
                        range_value = response.headers.get("content-range")
                        if range_value:
                            handler.send_header("Content-Range", range_value)
                        payload = b""
                    handler.send_header("Accept-Ranges", "bytes")
                    handler.send_header("Cache-Control", "no-store")
                    handler.send_header("Access-Control-Allow-Origin", "*")
                    handler.end_headers()
                    if head:
                        return
                    if payload:
                        _write(handler, payload)
                    else:
                        for chunk in response.iter_bytes():
                            if not _write(handler, chunk):
                                break
        except (BrokenPipeError, ConnectionResetError):
            # The player stopped/seeked and closed the connection: normal.
            pass
        except (httpx.HTTPError, OSError, ValueError) as exc:
            print(f"[eiga-player] Proxy error: {exc}", file=sys.stderr)
            if not responded:
                self._send(handler, 502, "text/plain; charset=utf-8",
                           b"" if head else f"Proxy error: {exc}".encode(
                               "utf-8", errors="replace"))

    def handler_class(self):
        player = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, fmt: str, *args) -> None:
                if player.request.verbose:
                    super().log_message(fmt, *args)

            def _params(self):
                parts = urlsplit(self.path)
                return parts.path, parse_qs(parts.query)

            def do_GET(self) -> None:
                path, params = self._params()
                if path == "/player":
                    token = params.get("t", [""])[0]
                    if not hmac.compare_digest(token, player.page_token):
                        player._send(self, 403, "text/plain", b"Forbidden")
                        return
                    body = player.player_html(player.proxy_url(player.target)).encode("utf-8")
                    player._send(self, 200, "text/html; charset=utf-8", body)
                elif path == "/hls.min.js":
                    player._send(self, 200, "application/javascript",
                                 hls_script().encode("utf-8"))
                elif path == "/ping":
                    token = params.get("t", [""])[0]
                    if not hmac.compare_digest(token, player.page_token):
                        player._send(self, 403, "text/plain", b"Forbidden")
                        return
                    player.touch()
                    try:
                        self.send_response(204)
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                    except OSError:
                        pass
                elif path == "/media":
                    target = params.get("u", [""])[0]
                    token = params.get("t", [""])[0]
                    if not player.valid(target, token):
                        player._send(self, 403, "text/plain", b"Forbidden")
                        return
                    player._proxy(self, target)
                else:
                    player._send(self, 404, "text/plain", b"Not found")

            def do_HEAD(self) -> None:
                path, params = self._params()
                if path == "/media":
                    target = params.get("u", [""])[0]
                    token = params.get("t", [""])[0]
                    if player.valid(target, token):
                        player._proxy(self, target, head=True)
                    else:
                        player._send(self, 403, "text/plain", b"")
                else:
                    player._send(self, 404, "text/plain", b"")

        return Handler

    def serve(self) -> bool:
        server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler_class())
        port = server.server_address[1]
        page = f"http://127.0.0.1:{port}/player?t={self.page_token}"
        try:
            opened = webbrowser.open(page)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            print("[eiga-player] No browser opened. Copy this URL instead:",
                  file=sys.stderr)
            print(page)
            server.server_close()
            return False
        print(f"[eiga-player] Browser player: {page}")
        timer = None
        if self.request.timeout:
            timer = threading.Timer(self.request.timeout, server.shutdown)
            timer.daemon = True
            timer.start()
        watcher = threading.Thread(target=self._watch_idle, args=(server,), daemon=True)
        watcher.start()
        try:
            server.serve_forever(poll_interval=0.2)
        finally:
            self._stopped.set()
            if timer is not None:
                timer.cancel()
            server.server_close()
        return True
