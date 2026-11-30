import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from eiga_player import torrent
from torrent_fakes import FakeEntry, FakeInfo


class TorrentSelectionTests(unittest.TestCase):
    def test_initial_wait_environment_override(self):
        with patch.dict(os.environ, {"EIGA_TORRENT_INITIAL_WAIT": "120"}):
            self.assertEqual(torrent.config.initial_wait(), 120.0)
        with patch.dict(os.environ, {"EIGA_TORRENT_INITIAL_WAIT": "bad"}):
            self.assertEqual(torrent.config.initial_wait(), torrent.config.INITIAL_WAIT)

    def test_select_largest_video_and_magnet_index(self):
        info = FakeInfo([
            FakeEntry("readme.txt", 10),
            FakeEntry("clips/small.mp4", 100, offset=10),
            FakeEntry("clips/movie.mkv", 500, offset=110),
        ])
        selected = torrent.selection.select_file(info)
        self.assertEqual(selected.index, 2)
        self.assertEqual(selected.path, "clips/movie.mkv")
        self.assertEqual(selected.offset, 110)

        indexed = torrent.selection.select_file(info, 1)
        self.assertEqual(indexed.path, "clips/small.mp4")

    def test_select_rejects_torrent_without_video(self):
        with self.assertRaises(torrent.TorrentError):
            torrent.selection.select_file(
                FakeInfo([FakeEntry("a.txt", 10), FakeEntry("b.txt", 20)]))

    def test_select_rejects_empty_files(self):
        with self.assertRaises(torrent.TorrentError):
            torrent.selection.select_file(FakeInfo([FakeEntry("movie.mp4", 0)]))
        with self.assertRaises(torrent.TorrentError):
            torrent.selection.select_file(
                FakeInfo([FakeEntry("movie.mp4", 0)]), 0)

    def test_file_priorities(self):
        self.assertEqual(torrent.selection.file_priorities(3, 1), [0, 7, 0])

    def test_trackers_are_plain_strings(self):
        info = FakeInfo([])
        info.trackers = lambda: [SimpleNamespace(url="udp://tracker.example:6969",
                                                 tier=0)]
        self.assertEqual(torrent.selection.trackers(SimpleNamespace(trackers=[]), info),
                         ["udp://tracker.example:6969"])

    def test_magnet_index(self):
        self.assertEqual(torrent.selection.magnet_index("magnet:?xt=x&ix=2"), 2)
        self.assertIsNone(torrent.selection.magnet_index("magnet:?xt=x&ix=bad"))

    def test_parse_range(self):
        self.assertEqual(torrent.server.parse_range(None, 10), (0, 9, 200, None))
        self.assertEqual(torrent.server.parse_range("bytes=2-5", 10),
                         (2, 5, 206, "bytes 2-5/10"))
        self.assertEqual(torrent.server.parse_range("bytes=8-", 10),
                         (8, 9, 206, "bytes 8-9/10"))
        self.assertEqual(torrent.server.parse_range("bytes=-3", 10),
                         (7, 9, 206, "bytes 7-9/10"))
        self.assertEqual(torrent.server.parse_range("bytes=12-", 10)[2], 416)


if __name__ == "__main__":
    unittest.main()
