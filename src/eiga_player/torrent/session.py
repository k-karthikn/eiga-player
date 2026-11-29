"""libtorrent session setup, alerts and metadata resolution."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

import httpx

from .config import (
    FATAL_ALERTS,
    MAX_TORRENT_BYTES,
    METADATA_TIMEOUT,
    POLL_INTERVAL,
)
from .errors import TorrentError

if TYPE_CHECKING:
    from ..models import PlayRequest


def load_libtorrent() -> Any:
    """Import libtorrent lazily so the rest of the app works without it."""
    try:
        import libtorrent  # type: ignore[import-not-found]
    except ImportError as exc:
        raise TorrentError(
            "libtorrent is unavailable; reinstall eiga-player to restore torrent playback"
        ) from exc
    return libtorrent


def fetch_torrent(request: "PlayRequest") -> bytes:
    """Download a ``.torrent`` file with the request's headers."""
    try:
        with httpx.Client(follow_redirects=True,
                          timeout=httpx.Timeout(30.0, connect=10.0)) as client:
            response = client.get(request.url, headers=request.header_dict)
            response.raise_for_status()
            data = response.content
    except httpx.HTTPError as exc:
        raise TorrentError(f"could not download the .torrent file: {exc}") from exc
    if not data:
        raise TorrentError("the .torrent file was empty")
    if len(data) > MAX_TORRENT_BYTES:
        raise TorrentError("the .torrent file is too large")
    return data


def start_session(lt: Any) -> Any:
    """Create a libtorrent session with DHT, LSD, UPnP and NAT-PMP enabled."""
    session = lt.session(lt.session_params())
    session.set_alert_mask(lt.alert.category_t.all_categories)
    session.listen_on(0, 0)
    for method in ("start_dht", "start_lsd", "start_upnp", "start_natpmp"):
        try:
            getattr(session, method)()
        except Exception:
            pass
    return session


def configure_download(params: Any, lt: Any, save_path: str) -> Any:
    """Apply the shared sparse/sequential download settings."""
    params.save_path = save_path
    params.storage_mode = lt.storage_mode_t.storage_mode_sparse
    params.flags = (lt.add_torrent_params_flags_t.default_flags
                    | lt.add_torrent_params_flags_t.flag_sequential_download)
    return params


def add_params(lt: Any, info: Any, save_path: str, *,
               priorities: list[int] | None = None,
               tracker_urls: list[str] | None = None,
               dht_nodes: list[Any] | None = None) -> Any:
    """Build add-torrent params for an already-known torrent."""
    params = lt.add_torrent_params()
    params.ti = info
    configure_download(params, lt, save_path)
    if priorities is not None:
        params.file_priorities = priorities
    if tracker_urls:
        params.trackers = list(tracker_urls)
    if dht_nodes:
        params.dht_nodes = list(dht_nodes)
    return params


def status_error(status: Any) -> str:
    """Extract a human-readable error from a libtorrent status object."""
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


def pump_alerts(session: Any, stop: threading.Event, errors: list[str]) -> None:
    """Collect fatal libtorrent alerts until playback stops."""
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


def wait_metadata(handle: Any, info: Any, errors: list[str]) -> Any:
    """Return torrent metadata, waiting for a magnet's metadata if needed."""
    if info is not None:
        return info
    deadline = time.monotonic() + METADATA_TIMEOUT
    while True:
        if not handle.is_valid():
            raise TorrentError("the torrent was removed before metadata arrived")
        status = handle.status()
        if getattr(status, "has_metadata", False):
            return handle.get_torrent_info()
        error = status_error(status) or (errors[-1] if errors else "")
        if error:
            raise TorrentError(f"torrent error: {error}")
        if time.monotonic() >= deadline:
            raise TorrentError("timed out resolving magnet metadata; no peers responded")
        time.sleep(POLL_INTERVAL)
