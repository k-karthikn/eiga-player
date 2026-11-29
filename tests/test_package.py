import unittest
from unittest.mock import patch

import eiga_player
from eiga_player import PlayRequest, play, route
from eiga_player.browser import hls_script


class PackageApiTests(unittest.TestCase):
    def test_public_api_is_explicit(self):
        self.assertEqual(
            set(eiga_player.__all__),
            {"PlayRequest", "play", "route", "__version__"},
        )
        self.assertIs(play, route)
        self.assertTrue(eiga_player.__version__)

    def test_play_returns_bool_without_exiting(self):
        request = PlayRequest("magnet:?xt=x")
        with patch("eiga_player.router.backends.open_torrent", return_value=True):
            self.assertIs(play(request), True)
        with patch("eiga_player.router.backends.open_torrent", return_value=False):
            self.assertIs(route(request), False)

    def test_hls_asset_is_loadable_as_package_data(self):
        script = hls_script()
        self.assertTrue(script)
        self.assertIn("Hls", script)


if __name__ == "__main__":
    unittest.main()
