import unittest
from unittest.mock import patch

from eiga_player import choose, players
from eiga_player.models import PlayRequest

MP4 = "https://example.com/movie.mp4"


def installed(*keys):
    """Pretend exactly ``keys`` are installed; honour the capability rules."""
    specs = [players.get(key) for key in keys]

    def fake_find(spec):
        return "/usr/bin/" + spec.key if spec.key in keys else None

    def fake_available(request):
        return [spec for spec in specs if not players.missing(spec, request)]

    return (
        patch.object(choose.backends, "find_player", side_effect=fake_find),
        patch.object(choose.backends, "available", side_effect=fake_available),
    )


class CandidateTests(unittest.TestCase):
    def test_embed_pages_only_have_the_browser(self):
        request = PlayRequest("https://example.com/watch", kind="stream")
        self.assertEqual([choose.BROWSER], choose.candidates(request))

    def test_youtube_prefers_mpv(self):
        request = PlayRequest("https://www.youtube.com/watch?v=x")
        with patch.object(choose.backends, "find_player", return_value="/usr/bin/mpv"):
            self.assertEqual(["mpv"], choose.candidates(request))

    def test_youtube_falls_back_to_the_browser_without_mpv(self):
        request = PlayRequest("https://www.youtube.com/watch?v=x")
        with patch.object(choose.backends, "find_player", return_value=None):
            self.assertEqual([choose.BROWSER], choose.candidates(request))

    def test_media_lists_every_installed_player_and_the_browser(self):
        request = PlayRequest(MP4)
        find, available = installed("vlc", "mpv")
        with find, available:
            self.assertEqual(["vlc", "mpv", choose.BROWSER],
                             choose.candidates(request))


class ResolveTests(unittest.TestCase):
    def test_explicit_player_wins(self):
        request = PlayRequest(MP4, player="mpv")
        find, available = installed("vlc", "mpv")
        with find, available:
            self.assertEqual("mpv", choose.resolve(request))

    def test_explicit_player_that_is_not_installed_is_an_error(self):
        request = PlayRequest(MP4, player="vlc")
        find, available = installed("mpv")
        with find, available:
            with self.assertRaises(choose.ChoiceError) as caught:
                choose.resolve(request)
        self.assertIn("not installed", str(caught.exception))
        self.assertIn("mpv", str(caught.exception))

    def test_explicit_player_that_cannot_send_the_headers_is_an_error(self):
        request = PlayRequest(MP4, cookies="session=abc", player="vlc")
        find, available = installed("vlc", "mpv")
        with find, available:
            with self.assertRaises(choose.ChoiceError) as caught:
                choose.resolve(request)
        self.assertIn("cookies", str(caught.exception))

    def test_interactive_rejects_then_asks_again(self):
        request = PlayRequest(MP4, player="vlc")
        find, available = installed("mpv")
        asked = []

        def ask(options, req, default_key):
            asked.append(options)
            return "mpv"

        with find, available:
            self.assertEqual("mpv", choose.resolve(request, interactive=True, ask=ask))
        self.assertEqual([["mpv", choose.BROWSER]], asked)

    def test_saved_default_is_used_when_it_can_play(self):
        request = PlayRequest(MP4)
        find, available = installed("vlc", "mpv")
        with find, available:
            self.assertEqual("mpv", choose.resolve(request, default_player="mpv"))

    def test_saved_default_is_ignored_when_it_is_not_eligible(self):
        request = PlayRequest(MP4, cookies="session=abc")
        find, available = installed("vlc", "mpv")
        with find, available, patch.object(choose, "_warn") as warn:
            self.assertEqual("mpv", choose.resolve(request, default_player="vlc"))
        self.assertIn("cannot play", warn.call_args.args[0])

    def test_unknown_saved_default_is_reported(self):
        request = PlayRequest(MP4)
        find, available = installed("vlc", "mpv")
        with find, available, patch.object(choose, "_warn") as warn:
            self.assertEqual("vlc", choose.resolve(request, default_player="gone"))
        self.assertIn("unknown", warn.call_args.args[0])

    def test_a_single_candidate_is_used_without_asking(self):
        request = PlayRequest("https://example.com/watch", kind="stream")
        with patch.object(choose, "terminal_prompt") as prompt:
            self.assertEqual(choose.BROWSER,
                             choose.resolve(request, interactive=True, ask=prompt))
        prompt.assert_not_called()

    def test_the_menu_is_used_when_nothing_else_decides(self):
        request = PlayRequest(MP4)
        find, available = installed("vlc", "mpv")
        with find, available:
            target = choose.resolve(request, interactive=True,
                                    ask=lambda options, req, default: "mpv")
        self.assertEqual("mpv", target)

    def test_saved_default_skips_the_menu(self):
        request = PlayRequest(MP4)
        find, available = installed("vlc", "mpv")
        with find, available, patch.object(choose, "terminal_prompt") as prompt:
            self.assertEqual("mpv", choose.resolve(request, default_player="mpv",
                                                   interactive=True, ask=prompt))
        prompt.assert_not_called()

    def test_force_ask_shows_the_menu_even_with_a_saved_default(self):
        request = PlayRequest(MP4)
        find, available = installed("vlc", "mpv")
        asked = []

        def ask(options, req, default_key):
            asked.append(default_key)
            return "vlc"

        with find, available:
            self.assertEqual("vlc", choose.resolve(request, default_player="mpv",
                                                   interactive=True, ask=ask,
                                                   force_ask=True))
        # The saved default is still offered, but it no longer decides.
        self.assertEqual(["mpv"], asked)

    def test_non_interactive_falls_back_to_the_first_candidate(self):
        request = PlayRequest(MP4)
        find, available = installed("vlc", "mpv")
        with find, available:
            self.assertEqual("vlc", choose.resolve(request))


class TerminalPromptTests(unittest.TestCase):
    def setUp(self):
        self.request = PlayRequest(MP4, title="Leo")
        self.options = ["vlc", "mpv", choose.BROWSER]

    def ask(self, answer, default_key=""):
        with patch.object(choose, "_answer", return_value=answer):
            return choose.terminal_prompt(self.options, self.request, default_key)

    def test_number_selects_by_position(self):
        self.assertEqual("mpv", self.ask("2\n"))

    def test_empty_answer_takes_the_default(self):
        self.assertEqual("mpv", self.ask("\n", default_key="mpv"))

    def test_empty_answer_without_a_default_takes_the_first(self):
        self.assertEqual("vlc", self.ask("\n"))

    def test_name_is_accepted(self):
        self.assertEqual(choose.BROWSER, self.ask("browser\n"))

    def test_quit_cancels(self):
        self.assertIsNone(self.ask("q\n"))

    def test_end_of_input_cancels(self):
        self.assertIsNone(self.ask(None))

    def test_out_of_range_and_junk_are_rejected(self):
        self.assertIsNone(self.ask("9\n"))
        self.assertIsNone(self.ask("nonsense\n"))


if __name__ == "__main__":
    unittest.main()
