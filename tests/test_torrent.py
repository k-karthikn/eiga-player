import http.client
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from eiga_player import torrent
from eiga_player.models import PlayRequest


class FakeEntry:
    def __init__(self, path, size, offset=0):
        self.path = path
        self.size = size
        self.offset = offset


class FakeFiles:
    def __init__(self, entries):
        self.entries = entries

    def at(self, index):
        return self.entries[index]


class FakeInfo:
    def __init__(self, entries, piece_length=4):
        self.entries = entries
        self._piece_length = piece_length

    def num_files(self):
        return len(self.entries)

    def files(self):
        return FakeFiles(self.entries)

    def piece_length(self):
        return self._piece_length

    def num_pieces(self):
        return max(1, sum(entry.size for entry in self.entries) // self._piece_length)

    def trackers(self):
        return []


class FakeReader:
    def __init__(self, data, *, name="movie.mp4", timeout=False):
        self.data = data
        self.name = name
        self.total_size = len(data)
        self.timeout = timeout
        self.closed = False
        self.initial_waits = 0
        self.request_calls = 0

    def request_initial_pieces(self):
        self.request_calls += 1

    def wait_for_initial(self, timeout=None):
        self.initial_waits += 1

    def read_range(self, start, length):
        if self.timeout:
            raise torrent.PieceTimeout("piece is not available yet")
        yield self.data[start:start + length]

    def close(self):
        self.closed = True


class TorrentHelpersTests(unittest.TestCase):
    def test_initial_wait_environment_override(self):
        with patch.dict(os.environ, {"EIGA_TORRENT_INITIAL_WAIT": "120"}):
            self.assertEqual(torrent._initial_wait(), 120.0)
        with patch.dict(os.environ, {"EIGA_TORRENT_INITIAL_WAIT": "bad"}):
            self.assertEqual(torrent._initial_wait(), torrent.INITIAL_WAIT)

    def test_select_largest_video_and_magnet_index(self):
        info = FakeInfo([
            FakeEntry("readme.txt", 10),
            FakeEntry("clips/small.mp4", 100, offset=10),
            FakeEntry("clips/movie.mkv", 500, offset=110),
        ])
        selected = torrent._select_file(info)
        self.assertEqual(selected.index, 2)
        self.assertEqual(selected.path, "clips/movie.mkv")
        self.assertEqual(selected.offset, 110)

        indexed = torrent._select_file(info, 1)
        self.assertEqual(indexed.path, "clips/small.mp4")

    def test_select_rejects_torrent_without_video(self):
        with self.assertRaises(torrent.TorrentError):
            torrent._select_file(FakeInfo([FakeEntry("a.txt", 10), FakeEntry("b.txt", 20)]))

    def test_file_priorities(self):
        self.assertEqual(torrent._file_priorities(3, 1), [0, 7, 0])

    def test_trackers_are_plain_strings(self):
        info = FakeInfo([])
        info.trackers = lambda: [SimpleNamespace(url="udp://tracker.example:6969",
                                                 tier=0)]
        self.assertEqual(torrent._trackers(SimpleNamespace(trackers=[]), info),
                         ["udp://tracker.example:6969"])

    def test_magnet_index(self):
        self.assertEqual(torrent._magnet_index("magnet:?xt=x&ix=2"), 2)
        self.assertIsNone(torrent._magnet_index("magnet:?xt=x&ix=bad"))

    def test_parse_range(self):
        self.assertEqual(torrent._parse_range(None, 10), (0, 9, 200, None))
        self.assertEqual(torrent._parse_range("bytes=2-5", 10),
                         (2, 5, 206, "bytes 2-5/10"))
        self.assertEqual(torrent._parse_range("bytes=8-", 10),
                         (8, 9, 206, "bytes 8-9/10"))
        self.assertEqual(torrent._parse_range("bytes=-3", 10),
                         (7, 9, 206, "bytes 7-9/10"))
        self.assertEqual(torrent._parse_range("bytes=12-", 10)[2], 416)


class StreamServerTests(unittest.TestCase):
    def setUp(self):
        self.reader = FakeReader(b"0123456789")
        self.server, self.url = torrent._make_server(self.reader, "video/mp4")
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
        server, url = torrent._make_server(reader, "video/mp4")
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

    def test_missing_piece_returns_503(self):
        self.reader.timeout = True
        response = self._request("GET", self.path)
        self.assertEqual(response.status, 503)
        response.read()


class PieceReaderTests(unittest.TestCase):
    def _reader(self, directory, data, pieces):
        path = torrent.Path(directory) / "movie.mp4"
        path.write_bytes(data)
        info = FakeInfo([FakeEntry("movie.mp4", len(data))], piece_length=4)
        handle = SimpleNamespace(status=lambda flags=None: SimpleNamespace(
            pieces=pieces, error="", errc=None))
        lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
        return torrent._PieceReader(
            lt, None, handle, info,
            torrent.SelectedFile(0, "movie.mp4", len(data), 0), directory, [])

    def test_reads_across_piece_boundaries(self):
        data = b"abcdefghijkl"
        with tempfile.TemporaryDirectory() as directory:
            reader = self._reader(directory, data, [True, True, True])
            self.assertEqual(b"".join(reader.read_range(2, 7)), data[2:9])
            reader.close()

    def test_waits_only_for_verified_pieces(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self._reader(directory, b"abcdefghijkl", [True, False, True])
            with patch.object(torrent, "PIECE_TIMEOUT", 0.1):
                with self.assertRaises(torrent.PieceTimeout):
                    b"".join(reader.read_range(5, 2))
            reader.close()

    def test_initial_piece_deadlines(self):
        with tempfile.TemporaryDirectory() as directory:
            deadlines = []
            handle = SimpleNamespace(
                status=lambda flags=None: SimpleNamespace(pieces=[True] * 3,
                                                          error="", errc=None),
                set_piece_deadline=lambda index, ms: deadlines.append((index, ms)))
            info = FakeInfo([FakeEntry("movie.mp4", 12)], piece_length=4)
            lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
            reader = torrent._PieceReader(
                lt, None, handle, info,
                torrent.SelectedFile(0, "movie.mp4", 12, 0), directory, [])
            reader.request_initial_pieces()
            self.assertEqual(deadlines, [(0, 10000), (1, 10000), (2, 30000)])
            reader.close()

    def test_read_range_requests_deadline_for_needed_piece(self):
        with tempfile.TemporaryDirectory() as directory:
            deadlines = []
            handle = SimpleNamespace(
                status=lambda flags=None: SimpleNamespace(pieces=[False, True, True],
                                                          error="", errc=None),
                set_piece_deadline=lambda index, ms: deadlines.append((index, ms)))
            info = FakeInfo([FakeEntry("movie.mp4", 12)], piece_length=4)
            lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
            reader = torrent._PieceReader(
                lt, None, handle, info,
                torrent.SelectedFile(0, "movie.mp4", 12, 0), directory, [])
            with patch.object(torrent, "PIECE_TIMEOUT", 0.1):
                with self.assertRaises(torrent.PieceTimeout):
                    b"".join(reader.read_range(0, 1))
            self.assertEqual(deadlines, [(0, torrent.STREAM_DEADLINE_MS)])
            reader.close()

    def test_wait_refreshes_deadlines_until_piece_arrives(self):
        with tempfile.TemporaryDirectory() as directory:
            refreshes = 0

            def status(flags=None):
                return SimpleNamespace(pieces=[refreshes >= 2], error="", errc=None)

            def refresh():
                nonlocal refreshes
                refreshes += 1

            handle = SimpleNamespace(status=status,
                                     set_piece_deadline=lambda index, ms: None)
            info = FakeInfo([FakeEntry("movie.mp4", 4)], piece_length=4)
            lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
            reader = torrent._PieceReader(
                lt, None, handle, info,
                torrent.SelectedFile(0, "movie.mp4", 4, 0), directory, [])
            with patch.object(torrent, "REFRESH_INTERVAL", 0.0):
                with patch.object(torrent, "POLL_INTERVAL", 0.01):
                    reader._wait_pieces(
                        [0], 1.0, "piece {index} is not available yet", refresh=refresh)
            self.assertGreaterEqual(refreshes, 2)
            reader.close()

    def test_initial_wait_checks_moov_tail_only_when_needed(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self._reader(directory, b"abcdefghijkl", [True] * 3)
            calls = []
            reader._wait_pieces = lambda indexes, timeout, message, refresh=None: calls.append(
                tuple(indexes))
            reader.wait_for_initial()
            self.assertEqual(calls, [(0, 1), (2,)])
            reader.close()

            reader = self._reader(directory, b"moovabcdefgh", [True] * 3)
            calls = []
            reader._wait_pieces = lambda indexes, timeout, message, refresh=None: calls.append(
                tuple(indexes))
            reader.wait_for_initial()
            self.assertEqual(calls, [(0, 1)])
            reader.close()

    def test_initial_wait_skips_tail_for_non_mp4(self):
        with tempfile.TemporaryDirectory() as directory:
            path = torrent.Path(directory) / "movie.mkv"
            path.write_bytes(b"abcdefghijkl")
            info = FakeInfo([FakeEntry("movie.mkv", 12)], piece_length=4)
            handle = SimpleNamespace(status=lambda flags=None: SimpleNamespace(
                pieces=[True] * 3, error="", errc=None))
            lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
            reader = torrent._PieceReader(
                lt, None, handle, info,
                torrent.SelectedFile(0, "movie.mkv", 12, 0), directory, [])
            calls = []
            reader._wait_pieces = lambda indexes, timeout, message, refresh=None: calls.append(
                tuple(indexes))
            reader.wait_for_initial()
            self.assertEqual(calls, [(0, 1)])
            reader.close()

    def test_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            info = FakeInfo([FakeEntry("../outside.mp4", 4)])
            handle = SimpleNamespace(status=lambda flags=None: SimpleNamespace(
                pieces=[True], error="", errc=None))
            lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
            reader = torrent._PieceReader(
                lt, None, handle, info,
                torrent.SelectedFile(0, "../outside.mp4", 4, 0), directory, [])
            with self.assertRaises(torrent.TorrentError):
                b"".join(reader.read_range(0, 4))
            reader.close()


class OpenStreamTests(unittest.TestCase):
    def test_magnet_uses_priorities_and_sequential_download(self):
        info = FakeInfo([FakeEntry("notes.txt", 4), FakeEntry("movie.mp4", 16, 4)])

        class Params:
            def __init__(self):
                self.name = ""
                self.trackers = []
                self.dht_nodes = []
                self.ti = None
                self.save_path = None
                self.storage_mode = None
                self.flags = None
                self.file_priorities = None

        class Handle:
            def __init__(self, info):
                self.info = info
                self.sequential = False

            def is_valid(self):
                return True

            def status(self, flags=None):
                return SimpleNamespace(has_metadata=True, pieces=[True] * 4,
                                       error="", errc=None)

            def get_torrent_info(self):
                return self.info

            def set_sequential_download(self, value):
                self.sequential = value

        class Session:
            last_params = None
            last_handle = None

            def __init__(self, params):
                self.removed = []

            def set_alert_mask(self, mask):
                pass

            def listen_on(self, start, end):
                pass

            def start_dht(self):
                pass

            def start_lsd(self):
                pass

            def start_upnp(self):
                pass

            def start_natpmp(self):
                pass

            def pop_alerts(self):
                return []

            def add_torrent(self, params):
                Session.last_params = params
                Session.last_handle = Handle(params.ti or info)
                return Session.last_handle

            def remove_torrent(self, handle):
                self.removed.append(handle)

            def pause(self):
                pass

        fake_lt = SimpleNamespace(
            session=Session,
            session_params=lambda: object(),
            alert=SimpleNamespace(category_t=SimpleNamespace(all_categories=1)),
            storage_mode_t=SimpleNamespace(storage_mode_sparse=2),
            add_torrent_params_flags_t=SimpleNamespace(
                default_flags=4, flag_sequential_download=8),
            status_flags_t=SimpleNamespace(query_pieces=16),
            add_torrent_params=Params,
            torrent_info=lambda data: info,
            parse_magnet_uri=lambda url: Params(),
        )
        reader = FakeReader(b"x" * 16, name="movie.mp4")
        request = PlayRequest("magnet:?xt=urn:btih:abc&dn=movie&ix=1")
        with patch.object(torrent, "_load_libtorrent", return_value=fake_lt), \
             patch.object(torrent, "_PieceReader", return_value=reader):
            stream = torrent.open_stream(request)
            try:
                self.assertTrue(stream.url.startswith("http://127.0.0.1:"))
                self.assertEqual(Session.last_params.file_priorities, [0, 7])
                self.assertTrue(Session.last_handle.sequential)
                self.assertEqual(reader.initial_waits, 1)
                self.assertEqual(reader.request_calls, 1)
            finally:
                stream.stop()
        self.assertTrue(reader.closed)


if __name__ == "__main__":
    unittest.main()
