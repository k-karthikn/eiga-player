import unittest
from unittest.mock import patch

from eiga_player import backends, players, router
from eiga_player.models import PlayRequest
from eiga_player.preflight import ProbeResult


def outcome(success, reason=""):
    return backends.RunOutcome(success=success, reason=reason)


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


class TorrentRouterTests(unittest.TestCase):
    def test_magnet_streams_locally_before_os_handler(self):
        request = PlayRequest("magnet:?xt=x")
        stream = torrent_stream()
        with patch.object(router.torrent, "open_stream", return_value=stream) as open_stream, \
             patch.object(router.backends, "open_torrent") as handler, \
             patch.object(router.backends, "available",
                          return_value=[players.get("vlc")]), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(True)) as run, \
             patch.object(router.preflight, "probe") as probe:
            self.assertTrue(router.route(request))
        open_stream.assert_called_once_with(request)
        handler.assert_not_called()
        probe.assert_not_called()
        played = run.call_args.args[1]
        self.assertEqual(played.url, stream.url)
        self.assertEqual(played.kind, "media")
        self.assertEqual(played.headers, {})
        self.assertTrue(stream.stopped)

    def test_torrent_url_uses_local_stream(self):
        request = PlayRequest("https://example.com/movie.torrent")
        stream = torrent_stream()
        with patch.object(router.torrent, "open_stream", return_value=stream) as open_stream, \
             patch.object(router.backends, "available",
                          return_value=[players.get("vlc")]), \
             patch.object(router.backends, "run_player", return_value=outcome(True)):
            self.assertTrue(router.route(request))
        open_stream.assert_called_once_with(request)

    def test_torrent_failure_falls_back_to_os_handler(self):
        request = PlayRequest("magnet:?xt=x")
        with patch.object(router.torrent, "open_stream",
                          side_effect=router.torrent.TorrentError("no peers")), \
             patch.object(router.backends, "open_torrent", return_value=True) as handler:
            self.assertTrue(router.route(request))
        handler.assert_called_once_with("magnet:?xt=x")

    def test_unplayable_local_stream_falls_back_to_os_handler(self):
        stream = torrent_stream()
        request = PlayRequest("magnet:?xt=x")
        with patch.object(router.torrent, "open_stream", return_value=stream), \
             patch.object(router.backends, "available",
                          return_value=[players.get("vlc")]), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(False, reason="cancelled")), \
             patch.object(router.backends, "open_torrent", return_value=True) as handler:
            self.assertTrue(router.route(request))
        handler.assert_called_once_with("magnet:?xt=x")
        self.assertTrue(stream.stopped)

    def test_local_stream_is_not_reopened_in_another_player(self):
        stream = torrent_stream()
        with patch.object(router.torrent, "open_stream", return_value=stream), \
             patch.object(router.backends, "available",
                          return_value=[players.get("vlc"), players.get("mpv")]), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(False, reason="closed")) as run, \
             patch.object(router.backends, "open_torrent", return_value=True):
            self.assertTrue(router.route(PlayRequest("magnet:?xt=x")))
        self.assertEqual(1, run.call_count)


class YouTubeRouterTests(unittest.TestCase):
    def test_youtube_uses_mpv(self):
        request = PlayRequest("https://www.youtube.com/watch?v=x")
        with patch.object(router.backends, "find_player", return_value="/usr/bin/mpv"), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(True)) as run:
            self.assertTrue(router.route(request))
        self.assertEqual("mpv", run.call_args.args[0].key)

    def test_youtube_without_mpv_opens_the_page_in_the_browser(self):
        request = PlayRequest("https://www.youtube.com/watch?v=x")
        with patch.object(router.backends, "find_player", return_value=None), \
             patch.object(router.browser, "open_page", return_value=True) as opener:
            self.assertTrue(router.route(request))
        opener.assert_called_once_with(request)

    def test_forced_vlc_is_honoured_for_youtube(self):
        request = PlayRequest("https://www.youtube.com/watch?v=x", player="vlc")
        with patch.object(router.backends, "find_player", return_value="/usr/bin/vlc"), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(True)) as run:
            self.assertTrue(router.route(request))
        self.assertEqual("vlc", run.call_args.args[0].key)


class PageRouterTests(unittest.TestCase):
    def test_embed_page_opens_in_browser_without_probing(self):
        request = PlayRequest("https://embed.vidsrc.si/embed/tv/95479/1/1?autoplay=1")
        with patch.object(router.preflight, "probe") as probe, \
             patch.object(router.backends, "run_player") as run, \
             patch.object(router.browser, "open_page", return_value=True) as opener:
            self.assertTrue(router.route(request))
        probe.assert_not_called()
        run.assert_not_called()
        opener.assert_called_once_with(request)

    def test_media_urls_are_not_probed_before_playback(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe") as probe, \
             patch.object(router.backends, "available",
                          return_value=[players.get("vlc")]), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(True)) as run:
            self.assertTrue(router.route(request))
        probe.assert_not_called()
        self.assertEqual("vlc", run.call_args.args[0].key)

    def test_dead_page_candidate_is_skipped_for_the_next_one(self):
        request = PlayRequest("https://example.com/watch", kind="stream",
                              fallbacks=("https://backup.example/embed",))
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=False, reason="HTTP 404")), \
             patch.object(router.browser, "open_page", return_value=True) as opener:
            self.assertTrue(router.route(request))
        opener.assert_called_once()
        self.assertEqual("https://backup.example/embed", opener.call_args.args[0].url)

    def test_final_dead_page_is_still_opened(self):
        request = PlayRequest("https://example.com/watch", kind="stream")
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=False, reason="HTTP 404")), \
             patch.object(router.browser, "open_page", return_value=True) as opener:
            self.assertTrue(router.route(request))
        opener.assert_called_once_with(request)

    def test_explicit_player_is_honoured_for_a_page_url(self):
        request = PlayRequest("https://example.com/watch", kind="stream", player="mpv")
        with patch.object(router.backends, "find_player", return_value="/usr/bin/mpv"), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(True)) as run, \
             patch.object(router.browser, "open_page") as opener:
            self.assertTrue(router.route(request))
        self.assertEqual("mpv", run.call_args.args[0].key)
        opener.assert_not_called()


class MediaRouterTests(unittest.TestCase):
    def test_first_available_player_is_used(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "available",
                          return_value=[players.get("vlc"), players.get("mpv")]), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(True)) as run:
            self.assertTrue(router.route(request))
        self.assertEqual("vlc", run.call_args.args[0].key)
        self.assertEqual(1, run.call_count)

    def test_a_closed_or_failed_player_does_not_reopen_playback(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "available",
                          return_value=[players.get("vlc"), players.get("mpv")]), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(False, reason="closed")) as run, \
             patch.object(router.browser, "BrowserPlayer") as browser:
            self.assertFalse(router.route(request))
        self.assertEqual(1, run.call_count)
        browser.assert_not_called()

    def test_browser_target_uses_the_loopback_proxy(self):
        request = PlayRequest("https://example.com/movie.mp4", player="browser")
        with patch.object(router.browser, "BrowserPlayer") as browser, \
             patch.object(router.backends, "run_player") as run:
            browser.return_value.serve.return_value = True
            self.assertTrue(router.route(request))
        browser.return_value.serve.assert_called_once()
        run.assert_not_called()

    def test_player_removed_at_run_time_falls_back_to_the_browser(self):
        request = PlayRequest("https://example.com/movie.mp4", player="vlc")
        with patch.object(router.backends, "find_player", return_value="/usr/bin/vlc"), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(False, reason="vlc is not installed")), \
             patch.object(router.browser, "BrowserPlayer") as browser:
            browser.return_value.serve.return_value = True
            self.assertTrue(router.route(request))
        browser.return_value.serve.assert_called_once()

    def test_unreachable_media_still_tries_the_players(self):
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(router.backends, "available",
                          return_value=[players.get("mpv")]), \
             patch.object(router.backends, "run_player",
                          return_value=outcome(True)) as run:
            self.assertTrue(router.route(request))
        self.assertEqual("mpv", run.call_args.args[0].key)

    def test_second_candidate_is_tried_after_a_failure(self):
        request = PlayRequest("https://example.com/movie.mp4",
                              fallbacks=("https://backup.example/movie.mp4",))
        with patch.object(router.preflight, "probe",
                          return_value=ProbeResult(ok=True, media=True)), \
             patch.object(router.backends, "available",
                          return_value=[players.get("mpv")]), \
             patch.object(router.backends, "run_player",
                          side_effect=[outcome(False, reason="403"), outcome(True)]) as run:
            self.assertTrue(router.route(request))
        self.assertEqual(2, run.call_count)
        self.assertEqual("https://backup.example/movie.mp4", run.call_args.args[1].url)


if __name__ == "__main__":
    unittest.main()
