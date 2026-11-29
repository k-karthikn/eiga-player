"""Local torrent streaming for magnets and .torrent URLs.

libtorrent discovers peers and downloads the selected video sequentially. A small
loopback HTTP server exposes the downloaded bytes as an ordinary media URL, so
VLC/mpv and the existing player-window fallbacks do not need torrent support.
"""

from __future__ import annotations

import hmac
import mimetypes
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any, Iterator
from urllib.parse import quote, unquote

import httpx

from .models import PlayRequest


METADATA_TIMEOUT = 45.0
PIECE_TIMEOUT = 120.0
INITIAL_WAIT = 180.0
INITIAL_PIECE_COUNT = 2
HEAD_DEADLINE_MS = 10_000
TAIL_DEADLINE_MS = 30_000
STREAM_DEADLINE_MS = 5_000
REFRESH_INTERVAL = 2.0
POLL_INTERVAL = 0.2
CHUNK_SIZE = 256 * 1024
MAX_TORRENT_BYTES = 10 * 1024 * 1024

MP4_SUFFIXES = frozenset({".mp4", ".m4v", ".mov"})

PRIORITY_DISABLED = 0
PRIORITY_HIGH = 7

VIDEO_SUFFIXES = frozenset({
    ".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".ts", ".flv",
    ".wmv", ".mpeg", ".mpg", ".ogv", ".3gp", ".m2ts",
})

FATAL_ALERTS = frozenset({
    "torrent_error_alert", "metadata_failed_alert", "file_error_alert",
})


class TorrentError(RuntimeError):
    """The torrent could not be prepared or played."""


class PieceTimeout(TorrentError):
    """A required piece did not arrive in time."""


def _status(message: str) -> None:
    print(f"[eiga-player] {message}", flush=True)


def _initial_wait() -> float:
    raw = os.environ.get("EIGA_TORRENT_INITIAL_WAIT", "").strip()
    if not raw:
        return INITIAL_WAIT
    try:
        return min(600.0, max(5.0, float(raw)))
    except ValueError:
        return INITIAL_WAIT


def _load_libtorrent():
    try:
        import libtorrent  # type: ignore[import-not-found]
    except ImportError as exc:
        raise TorrentError(
            "libtorrent is unavailable; reinstall eiga-player to restore torrent playback"
        ) from exc
    return libtorrent


def _magnet_index(url: str) -> int | None:
    """Return a valid magnet ``ix=`` value, if present."""
    from urllib.parse import parse_qs, urlsplit

    values = parse_qs(urlsplit(url).query).get("ix")
    if not values:
        return None
    try:
        index = int(values[0])
    except (TypeError, ValueError):
        return None
    return index if index >= 0 else None


def _fetch_torrent(request: PlayRequest) -> bytes:
    headers = request.header_dict
    try:
        with httpx.Client(follow_redirects=True,
                          timeout=httpx.Timeout(30.0, connect=10.0)) as client:
            response = client.get(request.url, headers=headers)
            response.raise_for_status()
            data = response.content
    except httpx.HTTPError as exc:
        raise TorrentError(f"could not download the .torrent file: {exc}") from exc
    if not data:
        raise TorrentError("the .torrent file was empty")
    if len(data) > MAX_TORRENT_BYTES:
        raise TorrentError("the .torrent file is too large")
    return data


def _file_priorities(count: int, selected: int) -> list[int]:
    return [PRIORITY_HIGH if index == selected else PRIORITY_DISABLED
            for index in range(count)]


def _needs_tail_probe(filename: str) -> bool:
    """MP4 files may keep their ``moov`` atom at the end of the file."""
    suffix = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    return suffix in MP4_SUFFIXES


@dataclass(frozen=True)
class SelectedFile:
    index: int
    path: str
    size: int
    offset: int


def _select_file(info: Any, index: int | None = None) -> SelectedFile:
    """Choose the magnet ``ix=`` file, or the largest video in the torrent."""
    count = int(info.num_files())
    if count <= 0:
        raise TorrentError("the torrent contains no files")

    if index is not None:
        if index >= count:
            raise TorrentError(f"torrent file index {index} is out of range")
        entry = info.files().at(index)
    else:
        candidates: list[tuple[int, int, Any]] = []
        for position in range(count):
            entry = info.files().at(position)
            path = str(getattr(entry, "path", "") or "")
            size = int(entry.size)
            if size > 0 and Path(path).suffix.lower() in VIDEO_SUFFIXES:
                candidates.append((size, position, entry))
        if candidates:
            _, index, entry = max(candidates, key=lambda item: (item[0], -item[1]))
        elif count == 1:
            index = 0
            entry = info.files().at(0)
        else:
            raise TorrentError("no playable video file was found in the torrent")

    path = str(getattr(entry, "path", "") or "stream.mp4")
    return SelectedFile(index=index, path=path, size=int(entry.size),
                        offset=int(entry.offset))


def _trackers(params: Any, info: Any) -> list[str]:
    values = list(getattr(params, "trackers", None) or [])
    if values:
        return [str(value) for value in values if value]
    if info is None:
        return []
    try:
        return [str(entry.url) for entry in info.trackers() if entry.url]
    except Exception:
        return []


def _status_error(status: Any) -> str:
    message = str(getattr(status, "error", "") or "")
    if message:
        return message
    code = getattr(status, "errc", None)
    if code is not None:
        try:
            if int(code.value()) != 0:
                return str(code.message() or code)
        except Exception:
            pass
    return ""


def _pump_alerts(session: Any, stop: threading.Event, errors: list[str]) -> None:
    while not stop.is_set():
        try:
            alerts = session.pop_alerts()
        except Exception:
            return
        for alert in alerts:
            if type(alert).__name__ in FATAL_ALERTS:
                try:
                    message = str(alert.message())
                except Exception:
                    message = type(alert).__name__
                errors.append(message)
                del errors[:-10]
        stop.wait(POLL_INTERVAL)


def _wait_metadata(handle: Any, info: Any, errors: list[str]) -> Any:
    if info is not None:
        return info
    deadline = time.monotonic() + METADATA_TIMEOUT
    while True:
        if not handle.is_valid():
            raise TorrentError("the torrent was removed before metadata arrived")
        status = handle.status()
        if getattr(status, "has_metadata", False):
            return handle.get_torrent_info()
        error = _status_error(status) or (errors[-1] if errors else "")
        if error:
            raise TorrentError(f"torrent error: {error}")
        if time.monotonic() >= deadline:
            raise TorrentError("timed out resolving magnet metadata; no peers responded")
        time.sleep(POLL_INTERVAL)


class _PieceReader:
    """Read a file range only after every covering torrent piece is verified."""

    def __init__(self, lt: Any, session: Any, handle: Any, info: Any,
                 selected: SelectedFile, save_path: str, errors: list[str]):
        self.lt = lt
        self.session = session
        self.handle = handle
        self.selected = selected
        self.save_path = save_path
        self.errors = errors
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

    def _wait_pieces(self, indexes: list[int], timeout: float, message: str,
                     refresh: Any | None = None) -> None:
        deadline = time.monotonic() + timeout
        last_refresh = 0.0
        for index in indexes:
            while not self._piece_ready(index):
                now = time.monotonic()
                if refresh is not None and now - last_refresh >= REFRESH_INTERVAL:
                    refresh()
                    last_refresh = now
                status = self.handle.status()
                error = _status_error(status) or (self.errors[-1] if self.errors else "")
                if error:
                    raise TorrentError(f"torrent download failed: {error}")
                if now >= deadline:
                    raise PieceTimeout(
                        message.format(index=index, diagnostics=self._diagnostics()))
                time.sleep(POLL_INTERVAL)

    def request_piece(self, index: int) -> None:
        """Pull a piece on demand when the HTTP reader reaches it."""
        if index < 0 or index >= self.piece_count:
            return
        setter = getattr(self.handle, "set_piece_deadline", None)
        if setter is None:
            return
        try:
            if not self._piece_ready(index):
                setter(index, STREAM_DEADLINE_MS)
        except Exception:
            pass

    def _wait_for_piece(self, index: int) -> None:
        self._wait_pieces([index], PIECE_TIMEOUT,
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
        return list(range(first, min(last + 1, first + INITIAL_PIECE_COUNT)))

    def _tail_pieces(self, head: list[int]) -> list[int]:
        first, last = self._piece_bounds()
        return [index for index in range(max(first, last - INITIAL_PIECE_COUNT + 1),
                                         last + 1) if index not in head]

    def request_initial_pieces(self) -> None:
        """Ask libtorrent to fetch container header pieces before playback."""
        setter = getattr(self.handle, "set_piece_deadline", None)
        if setter is None or self.selected.size <= 0 or self.piece_count <= 0:
            return
        head = self._head_pieces()
        for index in head:
            try:
                setter(index, HEAD_DEADLINE_MS)
            except Exception:
                pass
        if _needs_tail_probe(self.selected.path):
            for index in self._tail_pieces(head):
                try:
                    setter(index, TAIL_DEADLINE_MS)
                except Exception:
                    pass

    def wait_for_initial(self, timeout: float = INITIAL_WAIT) -> None:
        """Wait for the pieces a player needs before starting playback."""
        if self.selected.size <= 0 or self.piece_count <= 0:
            return
        head = self._head_pieces()
        self._wait_pieces(head, timeout,
                          "initial piece {index} is not available yet ({diagnostics})",
                          refresh=self.request_initial_pieces)
        if not _needs_tail_probe(self.selected.path):
            return
        prefix_length = min(self.piece_length * len(head), 1024 * 1024)
        if b"moov" in self._read_ready_prefix(prefix_length):
            return
        self._wait_pieces(self._tail_pieces(head), timeout,
                          "moov piece {index} is not available yet ({diagnostics})",
                          refresh=self.request_initial_pieces)

    def read_range(self, start: int, length: int) -> Iterator[bytes]:
        if start < 0 or length < 0 or start + length > self.total_size:
            raise ValueError("range outside torrent file")
        position = start
        remaining = length
        while remaining:
            disk_offset = self.selected.offset + position
            piece_index = disk_offset // self.piece_length
            in_piece = disk_offset % self.piece_length
            take = min(remaining, self.piece_length - in_piece, CHUNK_SIZE)
            self._wait_for_piece(piece_index)
            try:
                with self._lock:
                    handle = self._open_file()
                    handle.seek(disk_offset)
                    data = handle.read(take)
            except FileNotFoundError:
                time.sleep(POLL_INTERVAL)
                continue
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


def _content_type(filename: str) -> str:
    return mimetypes.guess_type(filename)[0] or "video/mp4"


def _parse_range(value: str | None, total: int) -> tuple[int | None, int, int, str | None]:
    """Return ``(start, end, status, content_range)`` for an HTTP range."""
    invalid = (None, 0, 416, f"bytes */{total}")
    if total <= 0:
        return invalid
    if not value:
        return 0, total - 1, 200, None

    match = re.fullmatch(r"bytes=(\d*)-(\d*)", value.strip())
    if not match:
        return invalid
    start_text, end_text = match.groups()
    if not start_text and not end_text:
        return invalid

    if not start_text:
        suffix = int(end_text)
        if suffix <= 0:
            return invalid
        start = max(0, total - suffix)
        end = total - 1
    else:
        start = int(start_text)
        end = int(end_text) if end_text else total - 1
        if end < start:
            return invalid
    if start >= total:
        return invalid
    end = min(end, total - 1)
    return start, end, 206, f"bytes {start}-{end}/{total}"


class _StreamServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _make_server(reader: _PieceReader, content_type: str,
                 verbose: bool = False) -> tuple[_StreamServer, str]:
    token = secrets.token_urlsafe(24)
    filename = PurePosixPath(reader.name.replace("\\", "/")).name or "stream.mp4"

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            if verbose:
                _status("torrent HTTP: " + (format % args))

        def do_HEAD(self) -> None:
            self._serve(head=True)

        def do_GET(self) -> None:
            self._serve(head=False)

        def _valid_path(self) -> bool:
            parts = [unquote(part) for part in urlsplit_path(self.path).split("/")
                     if part]
            return (len(parts) == 2
                    and hmac.compare_digest(parts[0].encode("utf-8"),
                                            token.encode("utf-8"))
                    and parts[1] == filename)

        def _error(self, status: int, message: str, head: bool) -> None:
            body = message.encode("utf-8")
            self.close_connection = True
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            if not head:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def _headers(self, status: int, length: int,
                     content_range: str | None) -> None:
            self.close_connection = True
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            if content_range:
                self.send_header("Content-Range", content_range)
            self.send_header("Connection", "close")
            self.end_headers()

        def _serve(self, head: bool) -> None:
            if not self._valid_path():
                self._error(404, "not found", head)
                return
            start, end, status, content_range = _parse_range(
                self.headers.get("Range"), reader.total_size)
            if start is None:
                self._error(416, "unsatisfiable range", head)
                return

            length = end - start + 1
            if head:
                self._headers(status, length, content_range)
                return

            chunks = reader.read_range(start, end - start + 1)
            try:
                first = next(chunks)
            except PieceTimeout as exc:
                self._error(503, str(exc), head)
                return
            except TorrentError as exc:
                self._error(500, str(exc), head)
                return

            self._headers(status, length, content_range)
            try:
                self.wfile.write(first)
                for chunk in chunks:
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (PieceTimeout, TorrentError) as exc:
                if verbose:
                    _status(f"torrent stream stopped early: {exc}")
            self.close_connection = True

    server = _StreamServer(("127.0.0.1", 0), Handler)
    url = (f"http://127.0.0.1:{server.server_address[1]}/"
           f"{quote(token, safe='')}/{quote(filename, safe='')}")
    return server, url


def urlsplit_path(url: str) -> str:
    """Return only the path portion of a request target."""
    return url.split("?", 1)[0].split("#", 1)[0]


class TorrentStream:
    """A live local stream backed by a libtorrent session."""

    def __init__(self, url: str, session: Any, handle: Any, temp: TemporaryDirectory[str],
                 server: _StreamServer, thread: threading.Thread, reader: _PieceReader,
                 stop: threading.Event):
        self.url = url
        self._session = session
        self._handle = handle
        self._temp = temp
        self._server = server
        self._thread = thread
        self._reader = reader
        self._stop = stop
        self._stopped = False

    def __enter__(self) -> "TorrentStream":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.stop()

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self._stop.set()
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass
        if self._thread.is_alive():
            self._thread.join(timeout=2)
        self._reader.close()
        try:
            self._session.remove_torrent(self._handle)
        except Exception:
            pass
        try:
            self._session.pause()
        except Exception:
            pass
        try:
            self._temp.cleanup()
        except Exception:
            pass


def open_stream(request: PlayRequest) -> TorrentStream:
    """Start a torrent-backed local HTTP stream for a magnet or .torrent URL."""
    if not (request.is_magnet or request.is_torrent):
        raise TorrentError("the input is not a magnet link or .torrent URL")

    lt = _load_libtorrent()
    initial_info = None
    selected = None
    try:
        if request.is_magnet:
            params = lt.parse_magnet_uri(request.url)
            index = _magnet_index(request.url)
            title = params.name or request.title
        else:
            data = _fetch_torrent(request)
            initial_info = lt.torrent_info(data)
            params = lt.add_torrent_params()
            params.ti = initial_info
            index = None
            title = initial_info.name() or request.title
            selected = _select_file(initial_info, index)
            params.file_priorities = _file_priorities(initial_info.num_files(),
                                                     selected.index)
    except (OSError, RuntimeError, ValueError) as exc:
        raise TorrentError(f"invalid torrent input: {exc}") from exc

    temp = TemporaryDirectory(prefix="eiga-player-torrent-")
    stop = threading.Event()
    session = None
    handle = None
    server = None
    thread = None
    success = False
    try:
        session = lt.session(lt.session_params())
        session.set_alert_mask(lt.alert.category_t.all_categories)
        session.listen_on(0, 0)
        for method in ("start_dht", "start_lsd", "start_upnp", "start_natpmp"):
            try:
                getattr(session, method)()
            except Exception:
                pass

        params.save_path = temp.name
        params.storage_mode = lt.storage_mode_t.storage_mode_sparse
        params.flags = (lt.add_torrent_params_flags_t.default_flags
                        | lt.add_torrent_params_flags_t.flag_sequential_download)

        errors: list[str] = []
        threading.Thread(target=_pump_alerts, args=(session, stop, errors),
                         daemon=True).start()
        _status(f"Resolving torrent metadata: {title}")
        handle = session.add_torrent(params)
        info = _wait_metadata(handle, initial_info, errors)
        if selected is None:
            selected = _select_file(info, index)
        _status(f"Streaming torrent file: {selected.path}")

        if initial_info is None:
            # Magnet metadata arrives after the first add, so re-add once with
            # the selected file prioritized. A .torrent URL already had that
            # priority set before its only add.
            preferred = lt.add_torrent_params()
            preferred.ti = info
            preferred.save_path = temp.name
            preferred.storage_mode = lt.storage_mode_t.storage_mode_sparse
            preferred.flags = (lt.add_torrent_params_flags_t.default_flags
                               | lt.add_torrent_params_flags_t.flag_sequential_download)
            preferred.file_priorities = _file_priorities(info.num_files(), selected.index)
            preferred.trackers = _trackers(params, info)
            preferred.dht_nodes = list(getattr(params, "dht_nodes", None) or [])

            session.remove_torrent(handle)
            handle = session.add_torrent(preferred)
            try:
                handle.force_reannounce()
            except Exception:
                pass
            try:
                session.dht_announce(info.info_hash())
            except Exception:
                pass
        handle.set_sequential_download(True)
        errors.clear()

        reader = _PieceReader(lt, session, handle, info, selected, temp.name, errors)
        reader.request_initial_pieces()
        wait = _initial_wait()
        _status(f"Waiting for the first playable torrent pieces (up to {wait:.0f}s)...")
        reader.wait_for_initial(wait)
        server, url = _make_server(reader, _content_type(selected.path),
                                   verbose=request.verbose)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        _status(f"Local torrent stream ready at {url}")
        stream = TorrentStream(url, session, handle, temp, server, thread, reader, stop)
        success = True
        return stream
    except TorrentError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise TorrentError(f"torrent engine error: {exc}") from exc
    finally:
        if not success:
            stop.set()
            if server is not None:
                try:
                    server.shutdown()
                    server.server_close()
                except Exception:
                    pass
            if thread is not None and thread.is_alive():
                thread.join(timeout=2)
            if handle is not None and session is not None:
                try:
                    session.remove_torrent(handle)
                except Exception:
                    pass
            if session is not None:
                try:
                    session.pause()
                except Exception:
                    pass
            temp.cleanup()
