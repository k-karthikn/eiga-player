import unittest
from types import SimpleNamespace
from unittest.mock import patch

from eiga_player import router
from eiga_player.models import PlayRequest
from eiga_player.preflight import ProbeResult


def outcome(success, reason=""):
    return SimpleNamespace(success=success, reason=reason)


def player(success):
    instance = SimpleNamespace(play=lambda: success)
    return patch.object(router.webview_player, "WebviewPlayer", return_value=instance)


def native_window(available=True):
    return patch.object(router.webview_player, "webview_available",
                        return_value=available)


def torrent_stream():
    class Stream:
        def __init__(self):
            self.url = "http://127.0.0.1:1/token/movie.mp4"
            self.stopped = False

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            self.stopped = True

    return Stream()


class RouterTests(unittest.TestCase):
    def test_magnet_streams_locally_before_os_handler(self):
        request = PlayRequest("magnet:?xt=x")
        stream = torrent_stream()
        with patch.object(router.torrent, "open_stream", return_value=stream) as open_stream, \
             patch.object(router.backends, "open_torrent") as handler, \
             patch.object(router.preflight, "probe") as probe, \
             patch.object(router.backends, "find_executable", return_value="/usr/bin/vlc"), \
             patch.object(router.backends, "run_vlc", return_value=outcome(True)) as vlc:
            self.assertTrue(router.route(request))
        open_stream.assert_called_once_with(request)
        handler.assert_not_called()
        probe.assert_not_called()
        played = vlc.call_args[0][0]
        self.assertEqual(played.url, stream.url)
        self.assertEqual(played.kind, "media")
        self.assertEqual(played.headers, {})
        self.assertTrue(stream.stopped)

    def test_torrent_url_uses_local_stream(self):
        request = PlayRequest("https://example.com/movie.torrent")
        stream = torrent_stream()
        with patch.object(router.torrent, "open_stream", return_value=stream) as open_stream, \
             patch.object(router.backends, "find_executable", return_value="/usr/bin/vlc"), \
             patch.object(router.backends, "run_vlc", return_value=outcome(True)):
            self.assertTrue(router.route(request))
        open_stream.assert_called_once_with(request)

    def test_torrent_failure_falls_back_to_os_handler(self):
        request = PlayRequest("magnet:?xt=x")
        with patch.object(router.torrent, "open_stream",
                          side_effect=router.torrent.TorrentError("no peers")), \
             patch.object(router.backends, "open_torrent", return_value=True) as handler:
            self.assertTrue(router.route(request))
        handler.assert_called_once_with("magnet:?xt=x")

    def test_torrent_local_stream_failure_falls_back_to_os_handler(self):
        stream = torrent_stream()
        request = PlayRequest("magnet:?xt=x")
        with patch.object(router.torrent, "open_stream", return_value=stream), \
             patch.object(router, "_route_one", return_value=False), \
             patch.object(router.backends, "open_torrent", return_value=True) as handler:
            self.assertTrue(router.route(request))
        handler.assert_called_once_with("magnet:?xt=x")
        self.assertTrue(stream.stopped)

    def test_torrent_stream_vlc_failure_does_not_fall_back_to_mpv(self):
        stream = torrent_stream()
        with patch.object(router.torrent, "open_stream", return_value=stream), \
             patch.object(router.preflight, "probe") as probe, \
             patch.object(router.backends, "find_executable", return_value="/usr/bin/vlc"), \
             patch.object(router.backends, "run_vlc", return_value=outcome(False)), \
             patch.object(router.backends, "run_mpv") as mpv, \
             patch.object(router.backends, "open_torrent") as handler:
            self.assertTrue(router.route(PlayRequest("magnet:?xt=x")))
        probe.assert_not_called()
        mpv.assert_not_called()
        handler.assert_not_called()
        self.assertTrue(stream.stopped)

    def test_torrent_stream_uses_mpv_when_vlc_missing(self):
        stream = torrent_stream()
        with patch.object(router.torrent, "open_stream", return_value=stream), \
             patch.object(router.backends, "find_executable", return_value=None), \
             patch.object(router.backends, "run_vlc") as vlc, \
             patch.object(router.backends, "run_mpv", return_value=outcome(True)) as mpv:
            self.assertTrue(router.route(PlayRequest("magnet:?xt=x")))
        vlc.assert_not_called()
        self.assertEqual(mpv.call_args[0][0].url, stream.url)
        self.assertTrue(stream.stopped)

    def test_youtube_uses_mpv_only(self):
        request = PlayRequest("https://www.youtube.com/watch?v=x")
        with patch.object(router.backends, "run_mpv", return_value=outcome(True)) as mpv, \
             patch.object(router.backends, "run_vlc") as vlc:
            self.assertTrue(router.route(request))
        mpv.assert_called_once_with(request)
        vlc.assert_not_called()

    def test_youtube_uses_vlc_when_forced(self):
        request = PlayRequest("https://www.youtube.com/watch?v=x", player="vlc")
        with patch.object(router.backends, "run_vlc", return_value=outcome(True)) as vlc, \
             patch.object(router.backends, "run_mpv") as mpv:
            self.assertTrue(router.route(request))
        vlc.assert_called_once_with(request)
        mpv.assert_not_called()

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
             patch.object(router.backends, "find_executable", return_value="/usr/bin/vlc"), \
             patch.object(router.backends, "run_vlc", return_value=outcome(True)) as vlc, \
             patch.object(router.backends, "run_mpv") as mpv:
            self.assertTrue(router.route(request))
        vlc.assert_called_once_with(request)
        mpv.assert_not_called()

    def test_vlc_failure_or_close_does_not_fall_back(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "find_executable", return_value="/usr/bin/vlc"), \
             patch.object(router.backends, "run_vlc", return_value=outcome(False)), \
             patch.object(router.backends, "run_mpv") as mpv, \
             native_window(), player(True) as window, \
             patch.object(router.browser, "BrowserPlayer") as browser:
            self.assertTrue(router.route(request))
        mpv.assert_not_called()
        window.assert_not_called()
        browser.assert_not_called()

    def test_vlc_missing_falls_back_to_mpv(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "find_executable", return_value=None), \
             patch.object(router.backends, "run_vlc") as vlc, \
             patch.object(router.backends, "run_mpv", return_value=outcome(True)) as mpv:
            self.assertTrue(router.route(request))
        vlc.assert_not_called()
        mpv.assert_called_once_with(request)

    def test_cookies_use_mpv_by_default(self):
        request = PlayRequest("https://example.com/movie.mp4", cookies="session=abc")
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "run_vlc") as vlc, \
             patch.object(router.backends, "run_mpv", return_value=outcome(True)) as mpv:
            self.assertTrue(router.route(request))
        vlc.assert_not_called()
        mpv.assert_called_once_with(request)

        request = PlayRequest("https://example.com/movie.mp4",
                              headers={"X-Token": "secret"})
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "run_vlc") as vlc, \
             patch.object(router.backends, "run_mpv", return_value=outcome(True)):
            self.assertTrue(router.route(request))
        vlc.assert_not_called()

    def test_forced_vlc_uses_only_vlc(self):
        request = PlayRequest("https://example.com/movie.mp4", player="vlc")
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "run_vlc", return_value=outcome(False, reason="failed")) as vlc, \
             patch.object(router.backends, "run_mpv") as mpv, \
             native_window(), player(True) as window:
            self.assertTrue(router.route(request))
        vlc.assert_called_once_with(request)
        mpv.assert_not_called()
        window.assert_not_called()

    def test_forced_mpv_uses_only_mpv(self):
        request = PlayRequest("https://example.com/movie.mp4", player="mpv")
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "run_vlc") as vlc, \
             patch.object(router.backends, "run_mpv", return_value=outcome(False)) as mpv:
            self.assertFalse(router.route(request))
        vlc.assert_not_called()
        mpv.assert_called_once_with(request)

    def test_vlc_missing_and_mpv_failure_start_webview_window(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe", return_value=ProbeResult(ok=False)), \
             patch.object(router.backends, "find_executable", return_value=None), \
             patch.object(router.backends, "run_mpv", return_value=outcome(False)), \
             native_window(), player(True) as window, \
             patch.object(router.browser, "BrowserPlayer") as browser:
            self.assertTrue(router.route(request))
        window.assert_called_once_with(request)
        browser.assert_not_called()

    def test_vlc_missing_webview_failure_uses_emergency_browser_for_media(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe", return_value=ProbeResult(ok=False)), \
             patch.object(router.backends, "find_executable", return_value=None), \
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
