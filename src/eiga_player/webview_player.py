"""Native webview player window: OS WebView2/WebKitGTK, no browser chrome."""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
import threading
from http.server import ThreadingHTTPServer

from .browser import BrowserPlayer
from .models import PlayRequest


def _native_backend_available() -> bool:
    """Whether this machine has a usable native pywebview backend.

    Importing ``webview`` alone is not enough: on Linux it succeeds even when
    PyGObject or the WebKitGTK typelibs are absent, then pywebview prints GTK/Qt
    import tracebacks before failing. Check the same typelibs pywebview uses
    (``Gtk``, ``Gdk``, ``WebKit2`` and ``Soup``) so the router can go straight to
    the browser fallback when a native window cannot be created.
    """
    try:
        if importlib.util.find_spec("webview") is None:
            return False
        if not sys.platform.startswith("linux"):
            return True  # Windows WebView2 / macOS Cocoa is handled by pywebview
        if importlib.util.find_spec("gi") is None:
            return False
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        try:
            gi.require_version("WebKit2", "4.1")
            gi.require_version("Soup", "3.0")
        except ValueError:
            try:
                gi.require_version("WebKit2", "4.0")
                gi.require_version("Soup", "2.4")
            except ValueError:
                return False
        return True
    except Exception:
        return False


def webview_available() -> bool:
    """Whether pywebview and a usable native backend can be started."""
    if os.environ.get("EIGA_NO_WEBVIEW"):
        return False
    if not _native_backend_available():
        return False
    try:
        importlib.import_module("webview")
        return True
    except Exception:
        return False


class WebviewPlayer:
    """A normal player window backed by the OS webview, not a browser tab."""

    def __init__(self, request: PlayRequest):
        self.request = request
        self.proxy = BrowserPlayer(request)
        self.window = None
        self.timer: threading.Timer | None = None
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    def _is_page(self) -> bool:
        return self.request.is_page

    def _start_proxy(self) -> str:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.proxy.handler_class())
        port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.2}, daemon=True)
        self.thread.start()
        return f"http://127.0.0.1:{port}/player?t={self.proxy.page_token}"

    def _close(self) -> None:
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass

    def play(self) -> bool:
        if not webview_available():
            return False
        try:
            webview = importlib.import_module("webview")
        except Exception as exc:
            print(f"[eiga-player] Webview backend unavailable: {exc}", file=sys.stderr)
            return False
        try:
            url = self.request.url if self._is_page() else self._start_proxy()
            self.window = webview.create_window(
                self.request.title or "eiga-player", url=url,
                width=1280, height=720, min_size=(640, 360),
                resizable=True, fullscreen=False,
            )
            if self.request.timeout:
                self.timer = threading.Timer(self.request.timeout, self._close)
                self.timer.daemon = True
                self.timer.start()
            webview.start()
            print("[eiga-player] Webview player closed.")
            return True
        except Exception as exc:
            print(f"[eiga-player] Webview player failed: {exc}", file=sys.stderr)
            return False
        finally:
            if self.timer is not None:
                self.timer.cancel()
            if self.server is not None:
                self.server.shutdown()
                self.server.server_close()
            if self.thread is not None:
                self.thread.join(timeout=2)
