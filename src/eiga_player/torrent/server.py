"""Loopback HTTP server that exposes verified torrent bytes as a media URL."""

from __future__ import annotations

import hmac
import mimetypes
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, unquote

from .errors import PieceTimeout, TorrentError


def content_type(filename: str) -> str:
    """Guess a media content type for the selected torrent file."""
    return mimetypes.guess_type(filename)[0] or "video/mp4"


def parse_range(value: str | None,
                total: int) -> tuple[int | None, int, int, str | None]:
    """Return ``(start, end, status, content_range)`` for an HTTP range."""
    invalid = (None, 0, 416, f"bytes */{total}")
    if total <= 0:
        return invalid
    if not value:
        return 0, total - 1, 200, None

    match = re.fullmatch(r"bytes=(\d*)-(\d*)", value.strip())
    if not match:
        return invalid
    start_text, end_text = match.groups()
    if not start_text and not end_text:
        return invalid

    if not start_text:
        suffix = int(end_text)
        if suffix <= 0:
            return invalid
        start = max(0, total - suffix)
        end = total - 1
    else:
        start = int(start_text)
        end = int(end_text) if end_text else total - 1
        if end < start:
            return invalid
    if start >= total:
        return invalid
    end = min(end, total - 1)
    return start, end, 206, f"bytes {start}-{end}/{total}"


def urlsplit_path(url: str) -> str:
    """Return only the path portion of a request target."""
    return url.split("?", 1)[0].split("#", 1)[0]


class StreamServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(reader: Any, media_type: str,
                verbose: bool = False) -> tuple[StreamServer, str]:
    """Start a tokenized loopback range server for ``reader``."""
    token = secrets.token_urlsafe(24)
    filename = PurePosixPath(reader.name.replace("\\", "/")).name or "stream.mp4"

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            if verbose:
                print(f"[eiga-player] torrent HTTP: {format % args}", flush=True)

        def do_HEAD(self) -> None:
            self._serve(head=True)

        def do_GET(self) -> None:
            self._serve(head=False)

        def _valid_path(self) -> bool:
            parts = [unquote(part) for part in urlsplit_path(self.path).split("/")
                     if part]
            return (len(parts) == 2
                    and hmac.compare_digest(parts[0].encode("utf-8"),
                                            token.encode("utf-8"))
                    and parts[1] == filename)

        def _error(self, status: int, message: str, head: bool) -> None:
            body = message.encode("utf-8")
            self.close_connection = True
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            if not head:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def _headers(self, status: int, length: int,
                     content_range: str | None) -> None:
            self.close_connection = True
            self.send_response(status)
            self.send_header("Content-Type", media_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            if content_range:
                self.send_header("Content-Range", content_range)
            self.send_header("Connection", "close")
            self.end_headers()

        def _serve(self, head: bool) -> None:
            if not self._valid_path():
                self._error(404, "not found", head)
                return
            start, end, status, content_range = parse_range(
                self.headers.get("Range"), reader.total_size)
            if start is None:
                self._error(416, "unsatisfiable range", head)
                return

            length = end - start + 1
            if head:
                self._headers(status, length, content_range)
                return

            # Keep a range request open until its pieces verify. Returning 503
            # for a slow piece makes VLC/mpv abandon playback, so only real
            # torrent errors are reported as HTTP failures.
            chunks = reader.read_range(start, end - start + 1, timeout=None)
            try:
                first = next(chunks)
            except TorrentError as exc:
                self._error(500, str(exc), head)
                return

            self._headers(status, length, content_range)
            try:
                self.wfile.write(first)
                for chunk in chunks:
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (PieceTimeout, TorrentError) as exc:
                if verbose:
                    print(f"[eiga-player] torrent stream stopped early: {exc}",
                          flush=True)
            self.close_connection = True

    server = StreamServer(("127.0.0.1", 0), Handler)
    url = (f"http://127.0.0.1:{server.server_address[1]}/"
           f"{quote(token, safe='')}/{quote(filename, safe='')}")
    return server, url
