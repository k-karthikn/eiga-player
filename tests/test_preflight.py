import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx

from eiga_player.models import PlayRequest
from eiga_player.preflight import probe


class PreflightTests(unittest.TestCase):
    def _patch_client(self, response=None, error=None):
        client = MagicMock()
        client.__enter__.return_value.get.return_value = response
        if error is not None:
            client.__enter__.return_value.get.side_effect = error
        return patch("eiga_player.preflight.httpx.Client", return_value=client)

    def test_media_response(self):
        response = SimpleNamespace(status_code=206, is_success=True,
                                   headers={"content-type": "video/mp4; charset=binary"})
        request = PlayRequest("https://example.com/movie.mp4")
        with self._patch_client(response):
            result = probe(request)
        self.assertTrue(result.ok)
        self.assertTrue(result.media)
        self.assertFalse(result.html)

    def test_html_response(self):
        response = SimpleNamespace(status_code=200, is_success=True,
                                   headers={"content-type": "text/html"})
        with self._patch_client(response):
            result = probe(PlayRequest("https://example.com/watch"))
        self.assertTrue(result.html)
        self.assertFalse(result.media)

    def test_html_body_is_page_without_html_content_type(self):
        response = SimpleNamespace(status_code=200, is_success=True,
                                   headers={"content-type": "text/plain"},
                                   content=b"<!DOCTYPE html><html><body>embed</body></html>")
        with self._patch_client(response):
            result = probe(PlayRequest("https://example.com/video"))
        self.assertTrue(result.html)
        self.assertFalse(result.media)

    def test_transport_error(self):
        with self._patch_client(error=httpx.ConnectError("offline")):
            result = probe(PlayRequest("https://example.com/movie.mp4"))
        self.assertFalse(result.ok)
        self.assertIn("offline", result.reason)


if __name__ == "__main__":
    unittest.main()
