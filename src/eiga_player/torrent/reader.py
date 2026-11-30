"""Verified piece reads and on-demand deadlines for the selected torrent file."""

from __future__ import annotations

import threading
import time
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

from . import config
from .errors import PieceTimeout, TorrentError
from .selection import SelectedFile, needs_tail_probe
from .session import status_error


USE_DEFAULT_TIMEOUT = object()


class PieceReader:
    """Read a file range only after every covering torrent piece is verified."""

    def __init__(self, lt: Any, session: Any, handle: Any, info: Any,
                 selected: SelectedFile, save_path: str, errors: list[str],
                 stop: threading.Event | None = None):
        self.lt = lt
        self.session = session
        self.handle = handle
        self.selected = selected
        self.save_path = save_path
        self.errors = errors
        self.stop = stop
        self.piece_length = int(info.piece_length())
        self.piece_count = int(info.num_pieces())
        self._file: Any = None
        self._lock = threading.Lock()

    @property
    def name(self) -> str:
        return self.selected.path

    @property
    def total_size(self) -> int:
        return self.selected.size

    def _disk_path(self) -> Path:
        parts = PurePosixPath(self.selected.path.replace("\\", "/")).parts
        if any(part in {"..", "/"} for part in parts):
            raise TorrentError(f"unsafe torrent file path: {self.selected.path}")
        root = Path(self.save_path).resolve()
        path = root.joinpath(*parts).resolve()
        if path != root and root not in path.parents:
            raise TorrentError(f"unsafe torrent file path: {self.selected.path}")
        return path

    def _open_file(self) -> Any:
        if self._file is None:
            path = self._disk_path()
            if not path.is_file():
                raise FileNotFoundError(path)
            self._file = path.open("rb")
        return self._file

    def _piece_ready(self, index: int) -> bool:
        if index < 0 or index >= self.piece_count:
            return False
        try:
            status = self.handle.status(self.lt.status_flags_t.query_pieces)
            pieces = getattr(status, "pieces", None)
            return bool(pieces is not None and pieces[index])
        except Exception:
            return False

    def _diagnostics(self) -> str:
        try:
            status = self.handle.status()
            peers = getattr(status, "num_peers", "?")
            seeds = getattr(status, "num_seeds", "?")
            dht = getattr(status, "dht_nodes", "?")
            rate = float(getattr(status, "download_rate", 0.0) or 0.0) / 1024
            return (f"peers={peers}, seeds={seeds}, DHT nodes={dht}, "
                    f"download={rate:.1f} KiB/s")
        except Exception:
            return "peer status unavailable"

    def _wait_pieces(self, indexes: list[int], timeout: float | None, message: str,
                     refresh: Any | None = None) -> None:
        # ``timeout=None`` is used for HTTP range reads: a slow piece must never
        # become a 503, because players treat 503 as a fatal media error.
        deadline = time.monotonic() + timeout if timeout is not None else None
        last_refresh = 0.0
        for index in indexes:
            while not self._piece_ready(index):
                if self.stop is not None and self.stop.is_set():
                    raise TorrentError("torrent stream stopped")
                now = time.monotonic()
                if refresh is not None and now - last_refresh >= config.REFRESH_INTERVAL:
                    refresh()
                    last_refresh = now
                try:
                    status = self.handle.status()
                except Exception as exc:
                    raise TorrentError(
                        f"could not query torrent status: {exc}") from exc
                error = status_error(status) or (self.errors[-1] if self.errors else "")
                if error:
                    raise TorrentError(f"torrent download failed: {error}")
                if deadline is not None and now >= deadline:
                    raise PieceTimeout(
                        message.format(index=index, diagnostics=self._diagnostics()))
                time.sleep(config.POLL_INTERVAL)

    def request_piece(self, index: int) -> None:
        """Pull a piece on demand when the HTTP reader reaches it."""
        if index < 0 or index >= self.piece_count:
            return
        setter = getattr(self.handle, "set_piece_deadline", None)
        if setter is None:
            return
        try:
            if not self._piece_ready(index):
                setter(index, config.STREAM_DEADLINE_MS)
        except Exception:
            pass

    def _wait_for_piece(self, index: int,
                        timeout: float | None | object = USE_DEFAULT_TIMEOUT) -> None:
        if timeout is USE_DEFAULT_TIMEOUT:
            timeout = config.PIECE_TIMEOUT
        self._wait_pieces([index], timeout,
                          "piece {index} is not available yet ({diagnostics})",
                          refresh=lambda: self.request_piece(index))

    def _read_ready_prefix(self, length: int) -> bytes:
        """Read bytes from already-verified pieces to inspect the container."""
        try:
            with self._lock:
                handle = self._open_file()
                handle.seek(self.selected.offset)
                return handle.read(length)
        except (FileNotFoundError, OSError):
            return b""

    def _piece_bounds(self) -> tuple[int, int]:
        first = min(max(self.selected.offset // self.piece_length, 0),
                    self.piece_count - 1)
        last = min(max((self.selected.offset + self.selected.size - 1)
                       // self.piece_length, 0), self.piece_count - 1)
        return first, last

    def _head_pieces(self) -> list[int]:
        first, last = self._piece_bounds()
        return list(range(first, min(last + 1, first + config.INITIAL_PIECE_COUNT)))

    def _tail_pieces(self, head: list[int]) -> list[int]:
        first, last = self._piece_bounds()
        return [index for index in range(max(first, last - config.INITIAL_PIECE_COUNT + 1),
                                         last + 1) if index not in head]

    def request_initial_pieces(self) -> None:
        """Ask libtorrent to fetch container header pieces before playback."""
        setter = getattr(self.handle, "set_piece_deadline", None)
        if setter is None or self.selected.size <= 0 or self.piece_count <= 0:
            return
        head = self._head_pieces()
        for index in head:
            try:
                setter(index, config.HEAD_DEADLINE_MS)
            except Exception:
                pass
        if needs_tail_probe(self.selected.path):
            for index in self._tail_pieces(head):
                try:
                    setter(index, config.TAIL_DEADLINE_MS)
                except Exception:
                    pass

    def wait_for_initial(self, timeout: float = config.INITIAL_WAIT) -> None:
        """Wait for the pieces a player needs before starting playback."""
        if self.selected.size <= 0 or self.piece_count <= 0:
            return
        head = self._head_pieces()
        self._wait_pieces(head, timeout,
                          "initial piece {index} is not available yet ({diagnostics})",
                          refresh=self.request_initial_pieces)
        if not needs_tail_probe(self.selected.path):
            return
        prefix_length = min(self.piece_length * len(head), 1024 * 1024)
        if b"moov" in self._read_ready_prefix(prefix_length):
            return
        self._wait_pieces(self._tail_pieces(head), timeout,
                          "moov piece {index} is not available yet ({diagnostics})",
                          refresh=self.request_initial_pieces)

    def read_range(self, start: int, length: int, *,
                   timeout: float | None | object = USE_DEFAULT_TIMEOUT) -> Iterator[bytes]:
        if start < 0 or length < 0 or start + length > self.total_size:
            raise ValueError("range outside torrent file")
        position = start
        remaining = length
        while remaining:
            disk_offset = self.selected.offset + position
            piece_index = disk_offset // self.piece_length
            in_piece = disk_offset % self.piece_length
            take = min(remaining, self.piece_length - in_piece, config.CHUNK_SIZE)
            self._wait_for_piece(piece_index, timeout)
            try:
                with self._lock:
                    handle = self._open_file()
                    handle.seek(disk_offset)
                    data = handle.read(take)
            except FileNotFoundError:
                time.sleep(config.POLL_INTERVAL)
                continue
            except OSError as exc:
                raise TorrentError(f"could not read verified torrent bytes: {exc}") from exc
            if not data:
                raise TorrentError("the torrent file disappeared during playback")
            yield data
            position += len(data)
            remaining -= len(data)

    def close(self) -> None:
        with self._lock:
            if self._file is not None:
                try:
                    self._file.close()
                finally:
                    self._file = None
