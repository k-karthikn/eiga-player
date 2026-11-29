import http.client
import threading
import unittest
from urllib.parse import urlsplit

from eiga_player import torrent
from torrent_fakes import FakeReader


class StreamServerTests(unittest.TestCase):
    def setUp(self):
        self.reader = FakeReader(b"0123456789")
        self.server, self.url = torrent.server.make_server(self.reader, "video/mp4")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        parts = urlsplit(self.url)
        self.host = parts.hostname
        self.port = parts.port
        self.path = parts.path

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _request(self, method, path, headers=None):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=5)
        try:
            connection.request(method, path, headers=headers or {})
            return connection.getresponse()
        finally:
            # Keep the connection object alive until the caller reads the body.
            self.addCleanup(connection.close)

    def test_full_get_and_head(self):
        response = self._request("GET", self.path)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.read(), b"0123456789")
        self.assertEqual(response.getheader("Accept-Ranges"), "bytes")

        response = self._request("HEAD", self.path)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.read(), b"")

    def test_range_requests(self):
        response = self._request("GET", self.path, {"Range": "bytes=2-5"})
        self.assertEqual(response.status, 206)
        self.assertEqual(response.getheader("Content-Range"), "bytes 2-5/10")
        self.assertEqual(response.read(), b"2345")

        response = self._request("GET", self.path, {"Range": "bytes=-3"})
        self.assertEqual(response.status, 206)
        self.assertEqual(response.read(), b"789")

    def test_bad_path_and_range(self):
        response = self._request("GET", "/wrong/token/movie.mp4")
        self.assertEqual(response.status, 404)
        response.read()

        response = self._request("GET", "/%C3%A9/token/movie.mp4")
        self.assertEqual(response.status, 404)
        response.read()

        response = self._request("GET", self.path, {"Range": "bytes=20-"})
        self.assertEqual(response.status, 416)
        response.read()

    def test_filename_with_spaces_is_url_encoded(self):
        reader = FakeReader(b"abc", name="my movie.mp4")
        server, url = torrent.server.make_server(reader, "video/mp4")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        parts = urlsplit(url)
        self.assertIn("%20", parts.path)
        connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("GET", parts.path)
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.read(), b"abc")

    def test_head_does_not_wait_for_pieces(self):
        self.reader.timeout = True
        response = self._request("HEAD", self.path)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.read(), b"")

    def test_slow_piece_waits_instead_of_returning_503(self):
        self.reader.timeout = True
        self.reader.delay = 0.2
        response = self._request("GET", self.path, {"Range": "bytes=2-5"})
        self.assertEqual(response.status, 206)
        self.assertEqual(response.read(), b"2345")
        self.assertEqual(self.reader.range_timeouts, [None])

    def test_real_torrent_error_returns_500(self):
        self.reader.error = torrent.TorrentError("torrent failed")
        response = self._request("GET", self.path)
        self.assertEqual(response.status, 500)
        response.read()


if __name__ == "__main__":
    unittest.main()
