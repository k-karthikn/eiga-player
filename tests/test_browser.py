import io
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

import httpx

from eiga_player import browser as browser_module
from eiga_player.browser import BrowserPlayer, rewrite_hls
from eiga_player.browser_page import is_hls_source, render_player_page
from eiga_player.models import PlayRequest


def start_server(player):
    captured = {}

    def fake_open(url):
        captured["url"] = url
        return True

    patcher = patch("eiga_player.browser.webbrowser.open", side_effect=fake_open)
    patcher.start()
    thread = threading.Thread(target=player.serve, daemon=True)
    thread.start()
    for _ in range(50):
        if "url" in captured:
            break
        time.sleep(0.02)
    return captured["url"], thread, patcher


def stop_server(thread, patcher):
    thread.join(timeout=3)
    patcher.stop()


class BrowserTests(unittest.TestCase):
    def test_tokens(self):
        player = BrowserPlayer(PlayRequest("https://example.com/x.mp4"))
        url = "https://example.com/x.mp4"
        self.assertTrue(player.valid(url, player.token(url)))
        self.assertFalse(player.valid(url, "wrong"))
        self.assertFalse(player.valid("", player.token(url)))

    def test_closed_connection_is_ignored(self):
        handler = SimpleNamespace(wfile=SimpleNamespace(
            write=MagicMock(side_effect=BrokenPipeError("closed"))))
        self.assertFalse(browser_module._write(handler, b"data"))
        handler.wfile.write.assert_called_once_with(b"data")

    def test_rewrite_hls(self):
        def sign(url):
            return f"P({url})"

        text = "#EXTM3U\n#EXT-X-KEY:URI=\"key.bin\"\nseg1.ts\nhttps://cdn/seg2.ts\n"
        result = rewrite_hls(text, "https://example.com/hls/master.m3u8", sign)
        self.assertIn('URI="P(https://example.com/hls/key.bin)"', result)
        self.assertIn("P(https://example.com/hls/seg1.ts)", result)
        self.assertIn("P(https://cdn/seg2.ts)", result)

    def test_player_page(self):
        player = BrowserPlayer(PlayRequest("https://example.com/x.mp4", title="<Leo>"))
        page = player.player_html(player.proxy_url(player.target))
        self.assertIn("&lt;Leo&gt;", page)
        self.assertIn("/hls.min.js", page)
        self.assertIn("/media?u=", page)

    def test_player_page_detects_hls_behind_signed_proxy_url(self):
        player = BrowserPlayer(PlayRequest("https://example.com/path/master.m3u8"))
        media_url = player.proxy_url(player.target)
        self.assertTrue(is_hls_source(media_url))
        page = render_player_page("HLS", media_url)
        self.assertIn("const use_hls = true;", page)
        self.assertIn("Hls.isSupported()", page)

        mp4_url = BrowserPlayer(PlayRequest("https://example.com/x.mp4")).proxy_url(
            "https://example.com/x.mp4")
        self.assertFalse(is_hls_source(mp4_url))
        self.assertIn("const use_hls = false;", render_player_page("MP4", mp4_url))

    def test_open_page_failure_prints_url(self):
        request = PlayRequest("https://example.com/embed/1")
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("eiga_player.browser.webbrowser.open", return_value=False), \
             redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertFalse(browser_module.open_page(request))
        self.assertIn(request.url, stdout.getvalue())
        self.assertIn("No browser opened", stderr.getvalue())

    def test_serve_failure_prints_local_url(self):
        player = BrowserPlayer(PlayRequest("https://example.com/x.mp4"))
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("eiga_player.browser.webbrowser.open", return_value=False), \
             redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertFalse(player.serve())
        printed = stdout.getvalue()
        self.assertIn("http://127.0.0.1:", printed)
        self.assertIn("/player?t=", printed)
        self.assertIn("No browser opened", stderr.getvalue())

    def test_proxy_error_is_reported_without_raising(self):
        handler = SimpleNamespace(headers={}, send_response=MagicMock(),
                                  send_header=MagicMock(), end_headers=MagicMock(),
                                  wfile=SimpleNamespace(write=MagicMock()))
        player = BrowserPlayer(PlayRequest("https://example.com/x.mp4"))
        stderr = io.StringIO()
        with patch.object(browser_module.httpx, "Client",
                          side_effect=httpx.ConnectError("offline")), \
             redirect_stderr(stderr):
            player._proxy(handler, player.target)
        self.assertIn("Proxy error: offline", stderr.getvalue())
        handler.send_response.assert_called_with(502)
        handler.wfile.write.assert_called()

    def test_serve_opens_local_player(self):
        player = BrowserPlayer(PlayRequest("https://example.com/x.mp4", timeout=1))
        page, thread, patcher = start_server(player)
        try:
            response = httpx.get(page, trust_env=False)
            self.assertEqual(response.status_code, 200)
            self.assertIn("video", response.text)
            self.assertEqual(urlsplit(page).hostname, "127.0.0.1")
        finally:
            stop_server(thread, patcher)

    def test_proxy_forwards_headers_and_rewrites_playlist(self):
        class FakeStream:
            headers = {"content-type": "application/vnd.apple.mpegurl"}
            status_code = 200
            url = "https://example.com/hls/master.m3u8"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b"#EXTM3U\nseg1.ts\n"

            def iter_bytes(self):
                return iter(())

        calls = []

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def stream(self, method, url, headers=None):
                calls.append((url, dict(headers or {})))
                return FakeStream()

        fake = SimpleNamespace(Client=FakeClient, HTTPError=httpx.HTTPError,
                               Timeout=lambda *args, **kwargs: None)
        player = BrowserPlayer(PlayRequest(
            "https://example.com/hls/master.m3u8", referer="https://example.com/"))
        with patch.object(browser_module, "httpx", fake):
            page, thread, patcher = start_server(player)
            try:
                base = page.rsplit("/player", 1)[0].rstrip("/")
                media = base + player.proxy_url(player.target)
                response = httpx.get(media, headers={"Range": "bytes=0-10"}, trust_env=False)
                self.assertEqual(response.status_code, 200)
                self.assertIn("/media?u=", response.text)
                self.assertEqual(calls[0][0], player.target)
                self.assertEqual(calls[0][1]["Range"], "bytes=0-10")
                self.assertEqual(calls[0][1]["Referer"], "https://example.com/")

                denied = httpx.get(base + "/media?u=https://evil&t=bad", trust_env=False)
                self.assertEqual(denied.status_code, 403)
            finally:
                stop_server(thread, patcher)


if __name__ == "__main__":
    unittest.main()
