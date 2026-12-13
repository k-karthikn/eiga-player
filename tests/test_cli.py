import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from eiga_player import choose, config
from eiga_player.cli import (
    _interactive,
    _run_bundled_ytdlp,
    build_parser,
    build_request,
    main,
)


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
        request = build_request(["--player", "browser", "https://example.com/x.mp4"])
        self.assertEqual(request.player, "browser")

    def test_unknown_player_flag_is_rejected(self):
        with self.assertRaises(SystemExit), patch("sys.stderr", io.StringIO()):
            build_request(["--player", "not-a-player", "https://example.com/x.mp4"])

    def test_ask_flags_choose_how_the_menu_is_used(self):
        args = ["https://example.com/x.mp4"]
        self.assertFalse(_interactive(build_parser().parse_args(["--no-ask", *args])))
        with patch.object(choose, "can_prompt", return_value=True):
            self.assertTrue(_interactive(build_parser().parse_args(args)))
            self.assertTrue(_interactive(build_parser().parse_args(["--ask", *args])))

    def test_ask_flags_never_prompt_without_a_terminal(self):
        with patch.object(choose, "can_prompt", return_value=False), \
             patch("sys.stderr", io.StringIO()) as stderr:
            self.assertFalse(_interactive(
                build_parser().parse_args(["--ask", "https://example.com/x.mp4"])))
        self.assertIn("No terminal", stderr.getvalue())

    def test_json_input_and_env_suppress_the_menu(self):
        with patch.object(choose, "can_prompt", return_value=True), \
             patch.dict("os.environ", {"EIGA_NO_PROMPT": "1"}):
            self.assertFalse(_interactive(
                build_parser().parse_args(["https://example.com/x.mp4"])))
        with patch.object(choose, "can_prompt", return_value=True), \
             patch.dict("os.environ", {}, clear=True):
            self.assertFalse(_interactive(
                build_parser().parse_args(["--json", "request.json"])))

    def test_default_player_is_saved_and_exits_without_playing(self):
        with patch.object(config, "set_default_player",
                          return_value=Path("/tmp/config.toml")) as saved, \
             patch("eiga_player.cli.route") as route, \
             patch("sys.stdout", io.StringIO()) as stdout:
            self.assertEqual(main(["--default-player", "mpv"]), 0)
        saved.assert_called_once_with("mpv")
        route.assert_not_called()
        self.assertIn("saved in /tmp/config.toml", stdout.getvalue())

    def test_default_player_none_clears_the_saved_choice(self):
        with patch.object(config, "set_default_player",
                          return_value=Path("/tmp/config.toml")) as saved, \
             patch("sys.stdout", io.StringIO()):
            self.assertEqual(main(["--default-player", "none"]), 0)
        saved.assert_called_once_with(None)

    def test_show_config_prints_state_and_exits(self):
        with patch.object(config, "describe", return_value="default: mpv") as describe, \
             patch("eiga_player.cli.route") as route, \
             patch("sys.stdout", io.StringIO()) as stdout:
            self.assertEqual(main(["--show-config"]), 0)
        describe.assert_called_once_with()
        route.assert_not_called()
        self.assertIn("default: mpv", stdout.getvalue())

    def test_the_resolved_target_is_pinned_before_backgrounding(self):
        with patch.object(config, "default_player", return_value=None), \
             patch("eiga_player.cli.choose.resolve", return_value="mpv"), \
             patch("eiga_player.cli.detach.spawn", return_value=True) as spawn:
            self.assertEqual(main(["https://example.com/x.mp4"]), 0)
        self.assertEqual("mpv", spawn.call_args.args[0].player)

    def test_a_failed_choice_exits_with_a_usage_error(self):
        with patch.object(config, "default_player", return_value=None), \
             patch("eiga_player.cli.choose.resolve",
                   side_effect=choose.ChoiceError("vlc cannot play this")), \
             patch("eiga_player.cli.detach.spawn") as spawn, \
             patch("sys.stderr", io.StringIO()) as stderr:
            self.assertEqual(main(["https://example.com/x.mp4"]), 2)
        spawn.assert_not_called()
        self.assertIn("vlc cannot play this", stderr.getvalue())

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
