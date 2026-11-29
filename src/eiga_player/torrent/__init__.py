"""Local torrent streaming for magnets and .torrent URLs.

The implementation is split into focused modules:

- :mod:`config` - limits and tunables
- :mod:`errors` - public exceptions
- :mod:`selection` - which file to stream
- :mod:`session` - libtorrent setup, alerts and metadata
- :mod:`reader` - verified piece reads and deadlines
- :mod:`server` - loopback HTTP range server
- :mod:`stream` - stream lifecycle and :func:`open_stream`

Import the public names from this package; the submodules are implementation
details and may move as the engine grows.
"""

from __future__ import annotations

from . import config, errors, reader, selection, server, session, stream
from .errors import PieceTimeout, TorrentError
from .stream import TorrentStream, open_stream

__all__ = [
    "PieceTimeout",
    "TorrentError",
    "TorrentStream",
    "open_stream",
]
