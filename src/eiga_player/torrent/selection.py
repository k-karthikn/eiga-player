"""Choosing which file in a torrent to stream."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .config import (
    MP4_SUFFIXES,
    PRIORITY_DISABLED,
    PRIORITY_HIGH,
    VIDEO_SUFFIXES,
)
from .errors import TorrentError


@dataclass(frozen=True)
class SelectedFile:
    """The torrent file chosen for playback."""

    index: int
    path: str
    size: int
    offset: int


def magnet_index(url: str) -> int | None:
    """Return a valid magnet ``ix=`` value, if present."""
    values = parse_qs(urlsplit(url).query).get("ix")
    if not values:
        return None
    try:
        index = int(values[0])
    except (TypeError, ValueError):
        return None
    return index if index >= 0 else None


def file_priorities(count: int, selected: int) -> list[int]:
    """Download only the selected file."""
    return [PRIORITY_HIGH if index == selected else PRIORITY_DISABLED
            for index in range(count)]


def needs_tail_probe(filename: str) -> bool:
    """MP4 files may keep their ``moov`` atom at the end of the file."""
    suffix = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    return suffix in MP4_SUFFIXES


def select_file(info: Any, index: int | None = None) -> SelectedFile:
    """Choose the magnet ``ix=`` file, or the largest video in the torrent."""
    count = int(info.num_files())
    if count <= 0:
        raise TorrentError("the torrent contains no files")

    if index is not None:
        if index < 0 or index >= count:
            raise TorrentError(f"torrent file index {index} is out of range")
        try:
            entry = info.files().at(index)
        except (IndexError, RuntimeError, ValueError) as exc:
            raise TorrentError(f"torrent file index {index} is out of range") from exc
        if int(entry.size) <= 0:
            raise TorrentError("the selected torrent file is empty")
    else:
        candidates: list[tuple[int, int, Any]] = []
        for position in range(count):
            try:
                entry = info.files().at(position)
            except (IndexError, RuntimeError, ValueError) as exc:
                raise TorrentError("could not read torrent file list") from exc
            path = str(getattr(entry, "path", "") or "")
            size = int(entry.size)
            suffix = PurePosixPath(path.replace("\\", "/")).suffix.lower()
            if size > 0 and suffix in VIDEO_SUFFIXES:
                candidates.append((size, position, entry))
        if candidates:
            _, index, entry = max(candidates, key=lambda item: (item[0], -item[1]))
        elif count == 1:
            try:
                only = info.files().at(0)
            except (IndexError, RuntimeError, ValueError) as exc:
                raise TorrentError("could not read torrent file list") from exc
            if int(only.size) <= 0:
                raise TorrentError("the only torrent file is empty")
            index = 0
            entry = only
        else:
            raise TorrentError("no playable video file was found in the torrent")

    path = str(getattr(entry, "path", "") or "stream.mp4")
    return SelectedFile(index=index, path=path, size=int(entry.size),
                        offset=int(entry.offset))


def trackers(params: Any, info: Any) -> list[str]:
    """Return tracker URLs from the add params, falling back to the metadata."""
    values = list(getattr(params, "trackers", None) or [])
    if values:
        return [str(value) for value in values if value]
    if info is None:
        return []
    try:
        return [str(entry.url) for entry in info.trackers() if entry.url]
    except Exception:
        return []
