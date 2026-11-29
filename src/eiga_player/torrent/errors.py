"""Exceptions raised while preparing or streaming a torrent."""

from __future__ import annotations


class TorrentError(RuntimeError):
    """The torrent could not be prepared or played."""


class PieceTimeout(TorrentError):
    """A required piece did not arrive in time."""
