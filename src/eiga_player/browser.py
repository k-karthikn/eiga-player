"""Browser fallback without bundling a browser.

HTML/embed pages are handed to the OS browser. Direct media and HLS URLs are
served through a loopback proxy with a minimal HTML player page, so the source's
headers, referer and cookies still reach the media server.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import re
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qs, quote, urljoin, urlsplit

import httpx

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


def hls_script() -> str:
    """Return the vendored hls.js asset (a script, not a bundled browser).

    ``importlib.resources`` covers normal wheels/editable installs; frozen
    one-file builds can read the same file from PyInstaller's extraction dir.
    """
    try:
        return (files(__package__ or "eiga_player")
                .joinpath("assets/hls.min.js").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        bundle = getattr(sys, "_MEIPASS", None)
        if bundle:
            try:
                return (Path(bundle) / "eiga_player" / "assets" / "hls.min.js").read_text(
                    encoding="utf-8")
            except OSError:
                pass
        return ""


def rewrite_hls(text: str, base_url: str, sign) -> str:
    """Rewrite playlist entries and key URIs as signed proxy URLs."""
    lines = []
    for line in text.splitlines():
        if line.startswith("#"):
            def replace_uri(match: re.Match[str]) -> str:
                target = urljoin(base_url, match.group(1))
                return f'URI="{sign(target)}"'
            lines.append(re.sub(r'URI="([^"]+)"', replace_uri, line))
        elif line.strip():
            lines.append(sign(urljoin(base_url, line.strip())))
    return "\n".join(lines) + "\n"


def _write(handler: BaseHTTPRequestHandler, data: bytes) -> bool:
    """Write to the local client; a closed connection is not a proxy error."""
    try:
        handler.wfile.write(data)
        return True
    except (BrokenPipeError, ConnectionResetError):
        return False


class BrowserPlayer:
    """Loopback proxy plus a tiny HTML player, opened in the system browser."""

    def __init__(self, request: PlayRequest):
        self.request = request
        self.secret = secrets.token_hex(24)
        self.page_token = secrets.token_hex(24)
        self.target = request.url

    def token(self, url: str) -> str:
        digest = hmac.new(self.secret.encode("utf-8"), url.encode("utf-8"),
                          hashlib.sha256).hexdigest()
        return digest[:24]

    def valid(self, url: str, token: str) -> bool:
        return bool(url and token) and hmac.compare_digest(token, self.token(url))

    def proxy_url(self, url: str) -> str:
        return f"/media?u={quote(url, safe='')}&t={self.token(url)}"

    def player_html(self, media_url: str) -> str:
        title = html.escape(self.request.title)
        source = json.dumps(media_url)
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>html,body{{margin:0;background:#000;color:#fff}}video{{width:100vw;height:100vh;display:block}}</style>
</head><body><video id="player" controls autoplay playsinline></video>
<script src="/hls.min.js"></script>
<script>
const source = {source};
const video = document.getElementById('player');
if (/\\.m3u8(?:\\?|$)/i.test(source) && window.Hls && Hls.isSupported()) {{
  const hls = new Hls({{enableWorker: true}});
  hls.loadSource(source);
  hls.attachMedia(video);
}} else {{
  video.src = source;
}}
</script></body></html>
"""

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
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _proxy(self, handler: BaseHTTPRequestHandler, target: str,
               head: bool = False) -> None:
        headers = dict(self.request.header_dict)
        requested_range = handler.headers.get("Range")
        if requested_range:
            headers["Range"] = requested_range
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
        try:
            server.serve_forever(poll_interval=0.2)
        finally:
            if timer is not None:
                timer.cancel()
            server.server_close()
        return True
