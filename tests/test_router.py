import unittest
from types import SimpleNamespace
from unittest.mock import patch

from eiga_player import router
from eiga_player.models import PlayRequest
from eiga_player.preflight import ProbeResult


def outcome(success):
    return SimpleNamespace(success=success)


def player(success):
    instance = SimpleNamespace(play=lambda: success)
    return patch.object(router.webview_player, "WebviewPlayer", return_value=instance)


def native_window(available=True):
    return patch.object(router.webview_player, "webview_available",
                        return_value=available)


class RouterTests(unittest.TestCase):
    def test_magnet_uses_torrent_handler(self):
        with patch.object(router.backends, "open_torrent", return_value=True) as torrent:
            self.assertTrue(router.route(PlayRequest("magnet:?xt=x")))
        torrent.assert_called_once()

    def test_youtube_uses_mpv_only(self):
        request = PlayRequest("https://www.youtube.com/watch?v=x")
        with patch.object(router.backends, "run_mpv", return_value=outcome(True)) as mpv, \
             patch.object(router.backends, "run_vlc") as vlc:
            self.assertTrue(router.route(request))
        mpv.assert_called_once_with(request)
        vlc.assert_not_called()

    def test_stream_page_uses_webview_window(self):
        request = PlayRequest("https://example.com/watch#watch", kind="stream")
        with native_window(), player(True) as window, \
             patch.object(router.browser, "open_page") as browser:
            self.assertTrue(router.route(request))
        window.assert_called_once_with(request)
        browser.assert_not_called()

    def test_html_probe_uses_webview_window(self):
        request = PlayRequest("https://example.com/page")
        probe = ProbeResult(ok=True, html=True)
        with patch.object(router.preflight, "probe", return_value=probe), \
             native_window(), player(True) as window, \
             patch.object(router.backends, "run_vlc") as vlc:
            self.assertTrue(router.route(request))
        vlc.assert_not_called()
        self.assertEqual(window.call_args[0][0].kind, "stream")

    def test_embed_url_is_loaded_as_page_without_preflight(self):
        request = PlayRequest("https://embed.vidsrc.si/embed/tv/95479/1/1?autoplay=1")
        with patch.object(router.preflight, "probe") as probe, \
             patch.object(router.backends, "run_vlc") as vlc, \
             native_window(), player(True) as window:
            self.assertTrue(router.route(request))
        probe.assert_not_called()
        vlc.assert_not_called()
        self.assertEqual(window.call_args[0][0].kind, "stream")

    def test_vlc_success(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "run_vlc", return_value=outcome(True)):
            self.assertTrue(router.route(request))

    def test_vlc_falls_back_to_mpv(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "run_vlc", return_value=outcome(False)), \
             patch.object(router.backends, "run_mpv", return_value=outcome(True)) as mpv:
            self.assertTrue(router.route(request))
        mpv.assert_called_once_with(request)

    def test_both_fail_start_webview_window(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe", return_value=ProbeResult(ok=False)), \
             patch.object(router.backends, "run_vlc", return_value=outcome(False)), \
             patch.object(router.backends, "run_mpv", return_value=outcome(False)), \
             native_window(), player(True) as window, \
             patch.object(router.browser, "BrowserPlayer") as browser:
            self.assertTrue(router.route(request))
        window.assert_called_once_with(request)
        browser.assert_not_called()

    def test_webview_failure_uses_emergency_browser_for_media(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe", return_value=ProbeResult(ok=False)), \
             patch.object(router.backends, "run_vlc", return_value=outcome(False)), \
             patch.object(router.backends, "run_mpv", return_value=outcome(False)), \
             native_window(), player(False), \
             patch.object(router.browser, "BrowserPlayer") as browser:
            browser.return_value.serve.return_value = True
            self.assertTrue(router.route(request))
        browser.return_value.serve.assert_called_once()

    def test_webview_failure_uses_emergency_browser_for_pages(self):
        request = PlayRequest("https://example.com/watch", kind="stream")
        with native_window(), player(False), \
             patch.object(router.browser, "open_page", return_value=True) as opener:
            self.assertTrue(router.route(request))
        opener.assert_called_once_with(request)

    def test_no_native_backend_skips_window_and_uses_browser(self):
        request = PlayRequest("https://example.com/watch", kind="stream")
        with native_window(False), player(True) as window, \
             patch.object(router.browser, "open_page", return_value=True) as opener:
            self.assertTrue(router.route(request))
        window.assert_not_called()
        opener.assert_called_once_with(request)

    def test_fallback_used_when_first_stream_page_fails(self):
        request = PlayRequest("https://example.com/watch", kind="stream",
                              fallbacks=("https://backup.example/embed",))
        with native_window(), \
             patch.object(router.webview_player, "WebviewPlayer") as window, \
             patch.object(router.browser, "open_page") as browser:
            window.return_value.play.side_effect = [False, True]
            self.assertTrue(router.route(request))
        self.assertEqual(["https://example.com/watch", "https://backup.example/embed"],
                         [call.args[0].url for call in window.call_args_list])
        browser.assert_not_called()

    def test_browser_fallback_reserved_for_final_candidate(self):
        request = PlayRequest("https://example.com/watch", kind="stream",
                              fallbacks=("https://backup.example/embed",))
        with native_window(), player(False), \
             patch.object(router.browser, "open_page", return_value=True) as browser:
            self.assertTrue(router.route(request))
        browser.assert_called_once()
        self.assertEqual("https://backup.example/embed", browser.call_args[0][0].url)

    def test_successful_primary_skips_fallbacks(self):
        request = PlayRequest("https://example.com/watch", kind="stream",
                              fallbacks=("https://backup.example/embed",))
        with native_window(), player(True) as window, \
             patch.object(router.browser, "open_page") as browser:
            self.assertTrue(router.route(request))
        window.assert_called_once()
        browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
