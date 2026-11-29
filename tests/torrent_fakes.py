"""Shared offline fakes for the torrent test modules."""

import time

from eiga_player import torrent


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
    def __init__(self, data, *, name="movie.mp4", timeout=False, delay=0.0,
                 error=None):
        self.data = data
        self.name = name
        self.total_size = len(data)
        self.timeout = timeout
        self.delay = delay
        self.error = error
        self.closed = False
        self.initial_waits = 0
        self.request_calls = 0
        self.range_timeouts = []

    def request_initial_pieces(self):
        self.request_calls += 1

    def wait_for_initial(self, timeout=None):
        self.initial_waits += 1

    def read_range(self, start, length, *, timeout=None):
        self.range_timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        if self.timeout and timeout is not None:
            raise torrent.PieceTimeout("piece is not available yet")
        if self.delay:
            time.sleep(self.delay)
        yield self.data[start:start + length]

    def close(self):
        self.closed = True
