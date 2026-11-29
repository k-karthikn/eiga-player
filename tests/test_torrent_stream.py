import unittest
from types import SimpleNamespace
from unittest.mock import patch

from eiga_player import torrent
from eiga_player.models import PlayRequest
from torrent_fakes import FakeEntry, FakeInfo, FakeReader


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
        with patch.object(torrent.session, "load_libtorrent", return_value=fake_lt), \
             patch.object(torrent.stream, "PieceReader", return_value=reader):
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
