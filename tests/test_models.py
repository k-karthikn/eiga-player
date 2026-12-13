import io
import json
import unittest
from unittest.mock import patch

from eiga_player.models import PlayRequest


class PlayRequestTests(unittest.TestCase):
    def test_from_json_text(self):
        request = PlayRequest.from_json_text(json.dumps({
            "url": "https://example.com/video.mp4",
            "title": "Leo",
            "referer": "https://example.com/",
            "headers": {"User-Agent": "test"},
            "cookies": "a=b",
            "kind": "media",
            "player": "vlc",
        }))
        self.assertEqual(request.title, "Leo")
        self.assertEqual(request.header_dict["Referer"], "https://example.com/")
        self.assertEqual(request.header_dict["Cookie"], "a=b")
        self.assertEqual(request.player, "vlc")

    def test_from_json_stdin(self):
        payload = json.dumps({"url": "https://example.com/video.mp4"})
        with patch("sys.stdin", io.StringIO(payload)):
            request = PlayRequest.from_json_file("-")
        self.assertEqual(request.url, "https://example.com/video.mp4")

    def test_rejects_unsupported_scheme(self):
        with self.assertRaises(ValueError):
            PlayRequest("ftp://example.com/video.mp4")

    def test_magnet_forces_kind(self):
        request = PlayRequest("magnet:?xt=urn:btih:abc")
        self.assertTrue(request.is_magnet)
        self.assertEqual(request.kind, "magnet")

    def test_kind_magnet_requires_magnet_or_torrent_url(self):
        with self.assertRaises(ValueError):
            PlayRequest("https://example.com/video.mp4", kind="magnet")
        request = PlayRequest("https://example.com/movie.torrent", kind="magnet")
        self.assertEqual(request.kind, "magnet")

    def test_torrent_url_detection(self):
        self.assertTrue(PlayRequest("https://example.com/movie.torrent").is_torrent)
        self.assertTrue(PlayRequest("https://example.com/movie.TORRENT?x=1").is_torrent)
        self.assertFalse(PlayRequest("https://example.com/movie.mp4").is_torrent)
        self.assertFalse(PlayRequest("magnet:?xt=x").is_torrent)

    def test_youtube_hosts(self):
        for url in ("https://www.youtube.com/watch?v=x", "https://youtu.be/x",
                    "https://m.youtube.com/watch?v=x"):
            self.assertTrue(PlayRequest(url).is_youtube, url)
        self.assertFalse(PlayRequest("https://example.com/youtube.mp4").is_youtube)

    def test_embed_and_stream_urls_are_pages(self):
        for url in ("https://embed.vidsrc.si/embed/tv/95479/1/1?autoplay=1",
                    "https://example.com/watch/123",
                    "https://example.com/watch#watch",
                    "https://example.com/movie.html"):
            self.assertTrue(PlayRequest(url).is_page, url)
        self.assertTrue(PlayRequest("https://example.com/x.mp4", kind="stream").is_page)

    def test_direct_media_is_not_page(self):
        for url in ("https://example.com/video.mp4",
                    "https://example.com/path/master.m3u8",
                    "https://example.com/video/stream.ts",
                    "https://example.com/watch/video.mp4",
                    "https://embed.example.com/e/movie.mkv"):
            self.assertFalse(PlayRequest(url).is_page, url)

    def test_header_names_are_case_insensitive_for_cookies_and_referer(self):
        request = PlayRequest(
            "https://example.com/x.mp4", referer="https://source.example/",
            cookies="fallback=1",
            headers={"cookie": "session=abc", "referer": "https://header.example/"})
        headers = request.header_dict
        self.assertEqual(headers["Cookie"], "session=abc")
        self.assertEqual(headers["Referer"], "https://header.example/")
        self.assertEqual(len(headers), 2)
        self.assertEqual(request.header_lines,
                         ["Cookie: session=abc", "Referer: https://header.example/"])

    def test_empty_header_name_is_rejected(self):
        with self.assertRaises(ValueError):
            PlayRequest("https://example.com/x", headers={"": "value"})

    def test_header_control_characters_are_dropped(self):
        request = PlayRequest("https://example.com/x", headers={
            "User-Agent": "ok", "X-Bad": "line\r\nbreak",
        })
        self.assertEqual(request.headers, {"User-Agent": "ok"})

    def test_invalid_timeout(self):
        with self.assertRaises(ValueError):
            PlayRequest("https://example.com/x", timeout=-1)

    def test_invalid_player(self):
        with self.assertRaises(ValueError):
            PlayRequest("https://example.com/x", player="not-a-player")

    def test_registry_players_are_accepted(self):
        for key in ("vlc", "mpv", "ffplay", "browser", "auto"):
            self.assertEqual(PlayRequest("https://example.com/x", player=key).player, key)

    def test_fallbacks_are_normalized_and_deduplicated(self):
        request = PlayRequest("https://example.com/watch", fallbacks=[
            " https://backup.example/embed ",
            "ftp://bad.example/x",
            "https://example.com/watch",
            " https://backup.example/embed ",
        ])
        self.assertEqual(("https://backup.example/embed",), request.fallbacks)
        self.assertEqual(("https://example.com/watch", "https://backup.example/embed"),
                         request.candidate_urls)

    def test_fallbacks_reject_non_strings(self):
        with self.assertRaises(ValueError):
            PlayRequest("https://example.com/watch", fallbacks=[42])

    def test_json_candidates_alias(self):
        request = PlayRequest.from_json_text(json.dumps({
            "url": "https://example.com/watch",
            "candidates": ["https://backup.example/embed"],
        }))
        self.assertEqual(("https://backup.example/embed",), request.fallbacks)


if __name__ == "__main__":
    unittest.main()
