import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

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


def fake_gi(reject=()):
    def require_version(name, version=None):
        for item in reject:
            if item == name or item == (name, version):
                raise ValueError(f"no {name} {version} typelib")
    return SimpleNamespace(require_version=MagicMock(side_effect=require_version))


class WebviewPlayerTests(unittest.TestCase):
    def test_availability_can_be_disabled(self):
        with patch.dict(os.environ, {"EIGA_NO_WEBVIEW": "1"}):
            self.assertFalse(webview_available())
        with patch.dict(sys.modules, {"webview": None}), \
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}), \
             patch.object(webview_player, "_native_backend_available", return_value=True):
            self.assertFalse(webview_available())

    def test_linux_without_gi_is_unavailable(self):
        def find_spec(name):
            return object() if name == "webview" else None
        with patch.object(webview_player.sys, "platform", "linux"), \
             patch.object(webview_player.importlib.util, "find_spec", side_effect=find_spec), \
             patch.dict(webview_player.os.environ, {"EIGA_NO_WEBVIEW": "", "DISPLAY": ":0"}, clear=False):
            self.assertFalse(webview_available())

    def test_linux_without_webkit2_typelib_is_unavailable(self):
        with patch.object(webview_player.sys, "platform", "linux"), \
             patch.object(webview_player.importlib.util, "find_spec", return_value=object()), \
             patch.dict(sys.modules, {"gi": fake_gi(reject={"WebKit2"})}), \
             patch.dict(webview_player.os.environ, {"EIGA_NO_WEBVIEW": "", "DISPLAY": ":0"}, clear=False):
            self.assertFalse(webview_available())

    def test_linux_without_soup_typelib_is_unavailable(self):
        with patch.object(webview_player.sys, "platform", "linux"), \
             patch.object(webview_player.importlib.util, "find_spec", return_value=object()), \
             patch.dict(sys.modules, {"gi": fake_gi(reject={"Soup"})}), \
             patch.dict(webview_player.os.environ, {"EIGA_NO_WEBVIEW": "", "DISPLAY": ":0"}, clear=False):
            self.assertFalse(webview_available())

    def test_linux_with_webkit2_4_0_fallback_is_available(self):
        module, _ = fake_webview()
        gi = fake_gi(reject={("WebKit2", "4.1"), ("Soup", "3.0")})
        with patch.object(webview_player.sys, "platform", "linux"), \
             patch.object(webview_player.importlib.util, "find_spec", return_value=object()), \
             patch.dict(sys.modules, {"gi": gi, "webview": module}), \
             patch.dict(webview_player.os.environ, {"EIGA_NO_WEBVIEW": "", "DISPLAY": ":0"}, clear=False):
            self.assertTrue(webview_available())
        calls = gi.require_version.call_args_list
        self.assertIn(call("Gdk", "3.0"), calls)
        self.assertIn(call("WebKit2", "4.0"), calls)
        self.assertIn(call("Soup", "2.4"), calls)

    def test_linux_without_display_is_unavailable(self):
        import importlib.util

        real_find = importlib.util.find_spec
        with patch.dict(webview_player.os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}, clear=False), \
             patch.object(webview_player.sys, "platform", "linux"), \
             patch.object(webview_player.importlib.util, "find_spec",
                          side_effect=lambda name: object() if name == "webview" else real_find(name)), \
             patch.dict(sys.modules, {"gi": None}):
            self.assertFalse(webview_player.webview_available())

    def test_linux_with_gtk_and_webkit2_is_available(self):
        module, _ = fake_webview()
        gi = fake_gi()
        with patch.object(webview_player.sys, "platform", "linux"), \
             patch.object(webview_player.importlib.util, "find_spec", return_value=object()), \
             patch.dict(sys.modules, {"gi": gi, "webview": module}), \
             patch.dict(webview_player.os.environ, {"EIGA_NO_WEBVIEW": "", "DISPLAY": ":0"}, clear=False):
            self.assertTrue(webview_available())
        calls = gi.require_version.call_args_list
        self.assertIn(call("Gtk", "3.0"), calls)
        self.assertIn(call("Gdk", "3.0"), calls)
        self.assertIn(call("WebKit2", "4.1"), calls)
        self.assertIn(call("Soup", "3.0"), calls)

    def test_media_uses_local_player_page(self):
        module, _ = fake_webview()
        request = PlayRequest("https://example.com/movie.mp4", title="Leo")
        with patch.dict(sys.modules, {"webview": module}), \
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}), \
             patch.object(webview_player, "_native_backend_available", return_value=True):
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
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}), \
             patch.object(webview_player, "_native_backend_available", return_value=True):
            self.assertTrue(WebviewPlayer(request).play())
        self.assertEqual(module.create_window.call_args.kwargs["url"], request.url)

    def test_timeout_closes_window(self):
        module, _ = fake_webview()
        request = PlayRequest("https://example.com/movie.mp4", timeout=2)
        with patch.dict(sys.modules, {"webview": module}), \
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}), \
             patch.object(webview_player, "_native_backend_available", return_value=True), \
             patch.object(webview_player.threading, "Timer") as timer:
            WebviewPlayer(request).play()
        timer.assert_called_once()
        self.assertEqual(timer.call_args[0][0], 2)

    def test_failure_returns_false(self):
        module, _ = fake_webview(create_error=RuntimeError("no display"))
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.dict(sys.modules, {"webview": module}), \
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}), \
             patch.object(webview_player, "_native_backend_available", return_value=True):
            self.assertFalse(WebviewPlayer(request).play())

    def test_failure_marker_in_stream_page_closes_window(self):
        module, window = fake_webview()
        window.evaluate_js = MagicMock(return_value="MEDIA_NOT_FOUND")
        request = PlayRequest("https://example.com/watch", kind="stream")
        player = WebviewPlayer(request)
        player.window = window
        with patch.object(player, "_close") as close:
            player._watch_failures()
        self.assertTrue(player._failed)
        close.assert_called_once()

    def test_missing_marker_does_not_report_failure(self):
        module, window = fake_webview()
        window.evaluate_js = MagicMock(return_value="Playing")
        request = PlayRequest("https://example.com/watch", kind="stream")
        player = WebviewPlayer(request)
        player.window = window
        with patch.object(player, "_close") as close, \
             patch.object(player, "_stop_watch") as stop:
            stop.wait.side_effect = [False, True]
            player._watch_failures()
        self.assertFalse(player._failed)
        close.assert_not_called()

    def test_page_error_makes_play_return_false(self):
        module, window = fake_webview()

        def start():
            player._failed = True
            player._close()

        module.start.side_effect = start
        request = PlayRequest("https://example.com/watch", kind="stream")
        player = WebviewPlayer(request)
        with patch.dict(sys.modules, {"webview": module}), \
             patch.dict(os.environ, {"EIGA_NO_WEBVIEW": ""}), \
             patch.object(webview_player, "_native_backend_available", return_value=True), \
             patch.object(player, "_watch_failures"):
            self.assertFalse(player.play())


if __name__ == "__main__":
    unittest.main()
