import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from eiga_player import webview_player
from eiga_player.models import PlayRequest
from eiga_player.webview_player import WebviewPlayer, webview_available


def fake_webview(create_error=None):
    window = SimpleNamespace(destroy=MagicMock())
    module = SimpleNamespace(
        create_window=MagicMock(return_value=window, side_effect=create_error),
        start=MagicMock(),
    )
    return module, window


class WebviewPlayerTests(unittest.TestCase):
    def test_availability_can_be_disabled(self):
        with patch.dict(os.environ, {"EIGA_NO_WEBVIEW": "1"}):
            self.assertFalse(webview_available())
        with patch.dict(sys.modules, {"webview": None}), \
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}):
            self.assertFalse(webview_available())

    def test_media_uses_local_player_page(self):
        module, _ = fake_webview()
        request = PlayRequest("https://example.com/movie.mp4", title="Leo")
        with patch.dict(sys.modules, {"webview": module}), \
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}):
            self.assertTrue(WebviewPlayer(request).play())
        module.start.assert_called_once()
        args, kwargs = module.create_window.call_args
        self.assertEqual(args[0], "Leo")
        self.assertTrue(kwargs["url"].startswith("http://127.0.0.1:"))
        self.assertIn("/player?t=", kwargs["url"])
        self.assertEqual(kwargs["width"], 1280)
        self.assertFalse(kwargs["fullscreen"])

    def test_stream_page_loads_directly(self):
        module, _ = fake_webview()
        request = PlayRequest("https://example.com/watch#watch", kind="stream")
        with patch.dict(sys.modules, {"webview": module}), \
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}):
            self.assertTrue(WebviewPlayer(request).play())
        self.assertEqual(module.create_window.call_args.kwargs["url"], request.url)

    def test_timeout_closes_window(self):
        module, _ = fake_webview()
        request = PlayRequest("https://example.com/movie.mp4", timeout=2)
        with patch.dict(sys.modules, {"webview": module}), \
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}), \
             patch.object(webview_player.threading, "Timer") as timer:
            WebviewPlayer(request).play()
        timer.assert_called_once()
        self.assertEqual(timer.call_args[0][0], 2)

    def test_failure_returns_false(self):
        module, _ = fake_webview(create_error=RuntimeError("no display"))
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.dict(sys.modules, {"webview": module}), \
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}):
            self.assertFalse(WebviewPlayer(request).play())


if __name__ == "__main__":
    unittest.main()
