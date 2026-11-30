import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from eiga_player import torrent
from torrent_fakes import FakeEntry, FakeInfo


class PieceReaderTests(unittest.TestCase):
    def _reader(self, directory, data, pieces):
        path = Path(directory) / "movie.mp4"
        path.write_bytes(data)
        info = FakeInfo([FakeEntry("movie.mp4", len(data))], piece_length=4)
        handle = SimpleNamespace(status=lambda flags=None: SimpleNamespace(
            pieces=pieces, error="", errc=None))
        lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
        return torrent.reader.PieceReader(
            lt, None, handle, info,
            torrent.selection.SelectedFile(0, "movie.mp4", len(data), 0), directory, [])

    def test_reads_across_piece_boundaries(self):
        data = b"abcdefghijkl"
        with tempfile.TemporaryDirectory() as directory:
            reader = self._reader(directory, data, [True, True, True])
            self.assertEqual(b"".join(reader.read_range(2, 7)), data[2:9])
            reader.close()

    def test_waits_only_for_verified_pieces(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self._reader(directory, b"abcdefghijkl", [True, False, True])
            with patch.object(torrent.config, "PIECE_TIMEOUT", 0.1):
                with self.assertRaises(torrent.PieceTimeout):
                    b"".join(reader.read_range(5, 2))
            reader.close()

    def test_range_reads_wait_indefinitely_when_requested(self):
        with tempfile.TemporaryDirectory() as directory:
            ready = []
            handle = SimpleNamespace(status=lambda flags=None: SimpleNamespace(
                pieces=[bool(ready)], error="", errc=None))
            info = FakeInfo([FakeEntry("movie.mp4", 4)], piece_length=4)
            (Path(directory) / "movie.mp4").write_bytes(b"abcd")
            lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
            reader = torrent.reader.PieceReader(
                lt, None, handle, info,
                torrent.selection.SelectedFile(0, "movie.mp4", 4, 0), directory, [])
            timer = threading.Timer(0.1, lambda: ready.append(True))
            timer.start()
            with patch.object(torrent.config, "POLL_INTERVAL", 0.01):
                self.assertEqual(b"".join(reader.read_range(1, 2, timeout=None)), b"bc")
            timer.join()
            reader.close()

    def test_stop_event_cancels_unbounded_wait(self):
        with tempfile.TemporaryDirectory() as directory:
            stop = threading.Event()
            handle = SimpleNamespace(status=lambda flags=None: SimpleNamespace(
                pieces=[False], error="", errc=None))
            info = FakeInfo([FakeEntry("movie.mp4", 4)], piece_length=4)
            (Path(directory) / "movie.mp4").write_bytes(b"abcd")
            lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
            reader = torrent.reader.PieceReader(
                lt, None, handle, info,
                torrent.selection.SelectedFile(0, "movie.mp4", 4, 0), directory, [],
                stop=stop)
            timer = threading.Timer(0.05, stop.set)
            timer.start()
            with patch.object(torrent.config, "POLL_INTERVAL", 0.01):
                with self.assertRaises(torrent.TorrentError):
                    b"".join(reader.read_range(0, 1, timeout=None))
            timer.join()
            reader.close()

    def test_status_error_becomes_torrent_error(self):
        with tempfile.TemporaryDirectory() as directory:
            info = FakeInfo([FakeEntry("movie.mp4", 4)], piece_length=4)
            (Path(directory) / "movie.mp4").write_bytes(b"abcd")
            handle = SimpleNamespace(status=lambda flags=None: 1/0,
                                     pieces=[False])
            lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
            reader = torrent.reader.PieceReader(
                lt, None, handle, info,
                torrent.selection.SelectedFile(0, "movie.mp4", 4, 0), directory, [])
            with patch.object(torrent.config, "POLL_INTERVAL", 0.01):
                with self.assertRaises(torrent.TorrentError):
                    b"".join(reader.read_range(0, 1, timeout=1))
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
            reader = torrent.reader.PieceReader(
                lt, None, handle, info,
                torrent.selection.SelectedFile(0, "movie.mp4", 12, 0), directory, [])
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
            reader = torrent.reader.PieceReader(
                lt, None, handle, info,
                torrent.selection.SelectedFile(0, "movie.mp4", 12, 0), directory, [])
            with patch.object(torrent.config, "PIECE_TIMEOUT", 0.1):
                with self.assertRaises(torrent.PieceTimeout):
                    b"".join(reader.read_range(0, 1))
            self.assertEqual(deadlines, [(0, torrent.config.STREAM_DEADLINE_MS)])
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
            reader = torrent.reader.PieceReader(
                lt, None, handle, info,
                torrent.selection.SelectedFile(0, "movie.mp4", 4, 0), directory, [])
            with patch.object(torrent.config, "REFRESH_INTERVAL", 0.0):
                with patch.object(torrent.config, "POLL_INTERVAL", 0.01):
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
            path = Path(directory) / "movie.mkv"
            path.write_bytes(b"abcdefghijkl")
            info = FakeInfo([FakeEntry("movie.mkv", 12)], piece_length=4)
            handle = SimpleNamespace(status=lambda flags=None: SimpleNamespace(
                pieces=[True] * 3, error="", errc=None))
            lt = SimpleNamespace(status_flags_t=SimpleNamespace(query_pieces=1))
            reader = torrent.reader.PieceReader(
                lt, None, handle, info,
                torrent.selection.SelectedFile(0, "movie.mkv", 12, 0), directory, [])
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
            reader = torrent.reader.PieceReader(
                lt, None, handle, info,
                torrent.selection.SelectedFile(0, "../outside.mp4", 4, 0), directory, [])
            with self.assertRaises(torrent.TorrentError):
                b"".join(reader.read_range(0, 4))
            reader.close()


if __name__ == "__main__":
    unittest.main()
