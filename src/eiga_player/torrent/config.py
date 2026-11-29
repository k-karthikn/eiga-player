"""Tunable limits and well-known values for torrent playback."""

from __future__ import annotations

import os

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


def initial_wait() -> float:
    """Seconds to wait for the first playable pieces, honoring the override."""
    raw = os.environ.get("EIGA_TORRENT_INITIAL_WAIT", "").strip()
    if not raw:
        return INITIAL_WAIT
    try:
        return min(600.0, max(5.0, float(raw)))
    except ValueError:
        return INITIAL_WAIT
