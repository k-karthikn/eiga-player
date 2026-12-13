import unittest
from unittest.mock import patch

from eiga_player import players
from eiga_player.models import PlayRequest


class RegistryTests(unittest.TestCase):
    def test_keys_are_unique(self):
        keys = [spec.key for spec in players.PLAYERS]
        self.assertEqual(len(keys), len(set(keys)))

    def test_vlc_and_mpv_are_first_class(self):
        self.assertTrue(players.get("mpv").ytdl)
        self.assertIn(players.COOKIES, players.get("mpv").carries)
        self.assertNotIn(players.COOKIES, players.get("vlc").carries)

    def test_unknown_key_is_a_key_error(self):
        with self.assertRaises(KeyError):
            players.get("not-a-player")

    def test_conditional_candidates_are_not_player_keys(self):
        self.assertIn("browser", players.TARGET_KEYS)
        self.assertIn("auto", players.TARGET_KEYS)
        self.assertNotIn("browser", players.PLAYER_KEYS)


class RequirementTests(unittest.TestCase):
    def test_plain_request_needs_nothing(self):
        request = PlayRequest("https://example.com/movie.mp4")
        self.assertEqual(frozenset(), players.required(request))

    def test_cookies_and_headers_are_separate_needs(self):
        cookies = PlayRequest("https://example.com/movie.mp4", cookies="a=b")
        self.assertEqual({players.COOKIES}, players.required(cookies))
        custom = PlayRequest("https://example.com/movie.mp4",
                             headers={"X-Token": "secret"})
        self.assertEqual({players.HEADERS}, players.required(custom))

    def test_dedicated_headers_do_not_count_as_generic_headers(self):
        request = PlayRequest("https://example.com/movie.mp4",
                              referer="https://example.com/",
                              headers={"User-Agent": "UA", "Referer": "https://x/"})
        self.assertEqual({players.REFERER, players.USER_AGENT},
                         players.required(request))

    def test_vlc_cannot_send_cookies_but_mpv_can(self):
        request = PlayRequest("https://example.com/movie.mp4", cookies="a=b")
        self.assertEqual({players.COOKIES}, players.missing(players.get("vlc"), request))
        self.assertEqual(frozenset(), players.missing(players.get("mpv"), request))

    def test_ffplay_accepts_generic_headers(self):
        request = PlayRequest("https://example.com/movie.mp4",
                              headers={"X-Token": "secret"})
        self.assertEqual(frozenset(), players.missing(players.get("ffplay"), request))

    def test_a_player_without_header_support_is_rejected(self):
        request = PlayRequest("https://example.com/movie.mp4", cookies="a=b")
        self.assertIn(players.COOKIES, players.missing(players.get("totem"), request))

    def test_display_names_lists_every_key(self):
        names = players.display_names().split(", ")
        self.assertEqual([spec.key for spec in players.PLAYERS], names)


class AvailabilityTests(unittest.TestCase):
    def test_only_installed_capable_players_are_returned(self):
        from eiga_player import backends
        request = PlayRequest("https://example.com/movie.mp4", cookies="a=b")
        installed = {spec.key: spec for spec in players.PLAYERS}

        def fake_find(spec):
            return "/usr/bin/" + spec.key if spec.key in {"vlc", "mpv", "totem"} else None

        with patch.object(backends, "find_player", side_effect=fake_find):
            found = backends.available(request)
        # VLC and Totem cannot send the cookie, so only mpv is eligible.
        self.assertEqual(["mpv"], [spec.key for spec in found])
        self.assertIn("totem", installed)

    def test_priority_order_is_respected(self):
        from eiga_player import backends
        request = PlayRequest("https://example.com/movie.mp4")
        with patch.object(backends, "find_player", return_value="/usr/bin/player"):
            found = [spec.key for spec in backends.available(request)]
        self.assertEqual("vlc", found[0])
        self.assertEqual("mpv", found[1])


if __name__ == "__main__":
    unittest.main()
