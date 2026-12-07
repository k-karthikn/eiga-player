import io
import json
import unittest
from unittest.mock import patch

from eiga_player.cli import _run_bundled_ytdlp, build_request, main


class CliTests(unittest.TestCase):
    def test_url_and_flags(self):
        request = build_request(["https://example.com/x.mp4", "--title", "Leo",
                                 "--referer", "https://example.com/",
                                 "--header", "User-Agent: test"])
        self.assertEqual(request.title, "Leo")
        self.assertEqual(request.headers["User-Agent"], "test")
        self.assertEqual(request.referer, "https://example.com/")
        self.assertEqual(request.player, "auto")

    def test_json_overrides(self):
        payload = json.dumps({"url": "https://example.com/x.mp4", "title": "Old", "player": "mpv"})
        with patch("sys.stdin", io.StringIO(payload)):
            request = build_request(["--json", "-", "--title", "New", "--timeout", "3"])
        self.assertEqual(request.title, "New")
        self.assertEqual(request.timeout, 3)
        self.assertEqual(request.player, "mpv")

    def test_repeatable_fallbacks(self):
        request = build_request(["https://example.com/watch", "--kind", "stream",
                                 "--fallback", "https://a.example/embed",
                                 "--fallback", "https://b.example/embed"])
        self.assertEqual(("https://a.example/embed", "https://b.example/embed"),
                         request.fallbacks)

    def test_player_flags(self):
        request = build_request(["--vlc", "https://example.com/x.mp4"])
        self.assertEqual(request.player, "vlc")
        request = build_request(["--mpv", "https://example.com/x.mp4"])
        self.assertEqual(request.player, "mpv")

    def test_json_fallbacks_extend_cli_fallbacks(self):
        payload = json.dumps({"url": "https://example.com/watch", "kind": "stream",
                              "candidates": ["https://a.example/embed",
                                             "https://b.example/embed"]})
        with patch("sys.stdin", io.StringIO(payload)):
            request = build_request(["--json", "-",
                                     "--fallback", "https://c.example/embed"])
        self.assertEqual(("https://a.example/embed", "https://b.example/embed",
                          "https://c.example/embed"), request.fallbacks)

    def test_invalid_header(self):
        with self.assertRaises(ValueError):
            build_request(["https://example.com/x", "--header", "broken"])

    def test_missing_input(self):
        with self.assertRaises(ValueError):
            build_request([])

    def test_main_exit_codes(self):
        with patch("eiga_player.cli.route", return_value=True):
            self.assertEqual(main(["--no-detach", "https://example.com/x"]), 0)
        with patch("eiga_player.cli.route", return_value=False):
            self.assertEqual(main(["--no-detach", "https://example.com/x"]), 1)
        self.assertEqual(main([]), 2)

    def test_main_backgrounds_by_default(self):
        with patch("eiga_player.cli.detach.spawn", return_value=True) as spawn:
            self.assertEqual(main(["https://example.com/x"]), 0)
        spawn.assert_called_once()
        self.assertEqual(spawn.call_args.args[0].url, "https://example.com/x")
        with patch("eiga_player.cli.detach.spawn", return_value=False):
            self.assertEqual(main(["https://example.com/x"]), 1)

    def test_main_respects_abbreviated_no_detach(self):
        with patch("eiga_player.cli.detach.spawn") as spawn, \
             patch("eiga_player.cli.route", return_value=True) as route:
            self.assertEqual(main(["--no-d", "https://example.com/x"]), 0)
        spawn.assert_not_called()
        route.assert_called_once()

    def test_internal_play_entry_point(self):
        payload = json.dumps({"url": "https://example.com/x"})
        with patch("sys.stdin", io.StringIO(payload)), \
             patch("eiga_player.router.route", return_value=True) as route:
            self.assertEqual(main(["--_play"]), 0)
        route.assert_called_once()
        self.assertEqual(route.call_args.args[0].url, "https://example.com/x")

    def test_internal_ytdlp_entry_point(self):
        with patch("yt_dlp.main", return_value=0) as entry:
            self.assertEqual(_run_bundled_ytdlp(["--version"]), 0)
        entry.assert_called_once_with(["--version"])
        with patch("eiga_player.cli._run_bundled_ytdlp", return_value=7) as delegate:
            self.assertEqual(main(["--_yt-dlp", "--version"]), 7)
        delegate.assert_called_once_with(["--version"])


if __name__ == "__main__":
    unittest.main()
