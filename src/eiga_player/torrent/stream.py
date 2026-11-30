"""Lifecycle for a local torrent-backed HTTP stream."""

from __future__ import annotations

import threading
from tempfile import TemporaryDirectory
from typing import Any

from ..models import PlayRequest
from . import config
from . import selection
from . import session as engine
from .errors import TorrentError
from .reader import PieceReader
from .server import content_type, make_server


def _status(message: str) -> None:
    print(f"[eiga-player] {message}", flush=True)


class TorrentStream:
    """A live local stream backed by a libtorrent session."""

    def __init__(self, url: str, session: Any, handle: Any,
                 temp: TemporaryDirectory[str], server: Any,
                 thread: threading.Thread, reader: PieceReader,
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
        try:
            self._reader.close()
        except Exception:
            pass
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

    lt = engine.load_libtorrent()
    initial_info = None
    selected = None
    try:
        if request.is_magnet:
            params = lt.parse_magnet_uri(request.url)
            index = selection.magnet_index(request.url)
            title = params.name or request.title
        else:
            data = engine.fetch_torrent(request)
            initial_info = lt.torrent_info(data)
            index = None
            title = initial_info.name() or request.title
            selected = selection.select_file(initial_info, index)
    except (OSError, RuntimeError, ValueError) as exc:
        raise TorrentError(f"invalid torrent input: {exc}") from exc

    temp = TemporaryDirectory(prefix="eiga-player-torrent-")
    stop = threading.Event()
    lt_session = None
    handle = None
    server = None
    thread = None
    reader: PieceReader | None = None
    success = False
    try:
        lt_session = engine.start_session(lt)
        if request.is_magnet:
            engine.configure_download(params, lt, temp.name)
        else:
            params = engine.add_params(
                lt, initial_info, temp.name,
                priorities=selection.file_priorities(initial_info.num_files(),
                                                     selected.index))

        errors: list[str] = []
        threading.Thread(target=engine.pump_alerts,
                         args=(lt_session, stop, errors), daemon=True).start()
        _status(f"Resolving torrent metadata: {title}")
        handle = lt_session.add_torrent(params)
        info = engine.wait_metadata(handle, initial_info, errors)
        if selected is None:
            selected = selection.select_file(info, index)
        _status(f"Streaming torrent file: {selected.path}")

        if initial_info is None:
            # Magnet metadata arrives after the first add, so re-add once with
            # the selected file prioritized. A .torrent URL already had that
            # priority set before its only add.
            preferred = engine.add_params(
                lt, info, temp.name,
                priorities=selection.file_priorities(info.num_files(), selected.index),
                tracker_urls=selection.trackers(params, info),
                dht_nodes=list(getattr(params, "dht_nodes", None) or []))
            lt_session.remove_torrent(handle)
            handle = lt_session.add_torrent(preferred)
            try:
                handle.force_reannounce()
            except Exception:
                pass
            try:
                lt_session.dht_announce(info.info_hash())
            except Exception:
                pass
        handle.set_sequential_download(True)
        errors.clear()

        reader = PieceReader(lt, lt_session, handle, info, selected, temp.name,
                             errors, stop=stop)
        reader.request_initial_pieces()
        wait = config.initial_wait()
        _status(f"Waiting for the first playable torrent pieces (up to {wait:.0f}s)...")
        reader.wait_for_initial(wait)
        server, url = make_server(reader, content_type(selected.path),
                                  verbose=request.verbose)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        _status(f"Local torrent stream ready at {url}")
        stream = TorrentStream(url, lt_session, handle, temp, server, thread, reader, stop)
        success = True
        return stream
    except TorrentError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise TorrentError(f"torrent engine error: {exc}") from exc
    finally:
        if not success:
            stop.set()
            if reader is not None:
                try:
                    reader.close()
                except Exception:
                    pass
            if server is not None:
                try:
                    server.shutdown()
                    server.server_close()
                except Exception:
                    pass
            if thread is not None and thread.is_alive():
                thread.join(timeout=2)
            if handle is not None and lt_session is not None:
                try:
                    lt_session.remove_torrent(handle)
                except Exception:
                    pass
            if lt_session is not None:
                try:
                    lt_session.pause()
                except Exception:
                    pass
            try:
                temp.cleanup()
            except Exception:
                pass
