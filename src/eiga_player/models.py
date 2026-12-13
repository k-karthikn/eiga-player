"""Validated input model: one URL plus the metadata needed to play it."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from . import players


# Internal argv markers: the binary doubles as a yt-dlp launcher and as the
# detached playback child that owns a player window after the CLI returns.
YTDLP_FLAG = "--_yt-dlp"
PLAY_FLAG = "--_play"

YOUTUBE_HOSTS = frozenset({
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtube-nocookie.com", "www.youtube-nocookie.com", "youtu.be",
})

MEDIA_SUFFIXES = frozenset({
    ".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".m3u8", ".mpd",
    ".ts", ".flv", ".wmv", ".mpeg", ".mpg", ".ogg", ".ogv",
})

TORRENT_SUFFIXES = frozenset({".torrent"})

# Paths that are web pages (embed/watch pages), not direct media files.
PAGE_PATH_RE = re.compile(
    r"(?:^|/)(?:embed|watch|e)(?:/|$)|\.(?:html?|php|aspx?|jsp)$",
    re.IGNORECASE,
)


def _clean_fallbacks(value: object) -> tuple[str, ...]:
    """Normalize an optional candidate list without accepting junk URLs."""
    if value is None:
        return ()
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ValueError("fallbacks must be a list of URLs")
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError("fallback URLs must be strings")
        url = item.strip()
        if not url or any(ord(char) < 32 for char in url):
            continue
        if urlsplit(url).scheme.lower() not in {"http", "https", "magnet"}:
            continue
        cleaned.append(url)
    return tuple(dict.fromkeys(cleaned))


def _clean_headers(value: object) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError("headers must be an object of string keys and values")
    clean: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise ValueError("header names and values must be strings")
        if not key:
            raise ValueError("header names must not be empty")
        if "\r" in key + item or "\n" in key + item:
            continue
        clean[key] = item
    return clean


def _canonical_header(name: str) -> str:
    """Use one spelling for headers that have dedicated CLI/backend options."""
    return {"referer": "Referer", "cookie": "Cookie",
            "user-agent": "User-Agent"}.get(name.lower(), name)


@dataclass(frozen=True)
class PlayRequest:
    """One final URL plus the metadata needed to play it."""

    url: str
    title: str = "Movie"
    referer: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    cookies: str = ""
    kind: str = "media"
    player: str = "auto"
    timeout: int = 0
    verbose: bool = False
    fallbacks: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("title", "referer", "cookies"):
            value = getattr(self, name)
            if value is None:
                object.__setattr__(self, name, "")
            elif not isinstance(value, str):
                raise ValueError(f"{name} must be a string.")
        if not isinstance(self.url, str) or not self.url.strip():
            raise ValueError("A final URL is required.")
        if any(ord(char) < 32 for char in self.url):
            raise ValueError("The URL contains control characters.")
        scheme = urlsplit(self.url).scheme.lower()
        if scheme not in {"http", "https", "magnet"}:
            raise ValueError(f"Unsupported URL scheme: {scheme or '(none)'}")
        if self.kind not in {"media", "stream", "magnet"}:
            raise ValueError("kind must be media, stream or magnet.")
        if self.player not in players.TARGET_KEYS:
            raise ValueError(
                "player must be auto, browser or one of: " + players.display_names())
        if not isinstance(self.timeout, int) or isinstance(self.timeout, bool) or self.timeout < 0:
            raise ValueError("timeout must be a non-negative integer.")
        object.__setattr__(self, "url", self.url.strip())
        if (self.kind == "magnet" and scheme != "magnet"
                and not (scheme in {"http", "https"}
                         and Path(urlsplit(self.url).path).suffix.lower()
                         in TORRENT_SUFFIXES)):
            raise ValueError("kind=magnet requires a magnet link or .torrent URL.")
        object.__setattr__(self, "headers", _clean_headers(self.headers))
        object.__setattr__(self, "fallbacks", tuple(
            url for url in _clean_fallbacks(self.fallbacks) if url != self.url.strip()))
        if self.is_magnet:
            object.__setattr__(self, "kind", "magnet")

    @property
    def candidate_urls(self) -> tuple[str, ...]:
        """Primary URL plus alternates, in the order they should be tried."""
        return (self.url, *self.fallbacks)

    @property
    def is_magnet(self) -> bool:
        return urlsplit(self.url).scheme.lower() == "magnet"

    @property
    def is_torrent(self) -> bool:
        parts = urlsplit(self.url)
        return (parts.scheme.lower() in {"http", "https"}
                and Path(parts.path).suffix.lower() in TORRENT_SUFFIXES)

    @property
    def is_youtube(self) -> bool:
        parts = urlsplit(self.url)
        host = (parts.hostname or "").lower()
        return (parts.scheme.lower() in {"http", "https"}
                and (host in YOUTUBE_HOSTS or host.endswith(".youtube.com")))

    @property
    def fragment(self) -> str:
        return urlsplit(self.url).fragment

    @property
    def is_hls(self) -> bool:
        return urlsplit(self.url).path.lower().endswith(".m3u8")

    @property
    def is_page(self) -> bool:
        """Whether the URL is an embed/watch page instead of a media file."""
        if self.kind == "stream" or self.fragment == "watch":
            return True
        parts = urlsplit(self.url)
        path = parts.path.lower()
        # A media file under /watch/ or /embed/ is still media, not a page.
        if path.endswith(tuple(MEDIA_SUFFIXES | TORRENT_SUFFIXES)):
            return False
        host = (parts.hostname or "").lower()
        if host.startswith("embed.") or host == "player":
            return True
        return bool(PAGE_PATH_RE.search(parts.path))

    @property
    def header_lines(self) -> list[str]:
        return [f"{key}: {value}" for key, value in self.header_dict.items()]

    @property
    def header_dict(self) -> dict[str, str]:
        result = {_canonical_header(key): value for key, value in self.headers.items()}
        names = {key.lower() for key in result}
        if self.referer and "referer" not in names:
            result["Referer"] = self.referer
        if self.cookies and "cookie" not in names:
            result["Cookie"] = self.cookies
        return result

    @classmethod
    def from_json(cls, data: object) -> "PlayRequest":
        if not isinstance(data, dict):
            raise ValueError("JSON input must be an object.")
        try:
            url = data["url"]
        except KeyError as exc:
            raise ValueError("JSON input requires a 'url' field.") from exc
        return cls(
            url=url,
            title=data.get("title", "Movie"),
            referer=data.get("referer", ""),
            headers=data.get("headers", {}),
            cookies=data.get("cookies", ""),
            kind=data.get("kind", "media"),
            player=data.get("player", "auto"),
            timeout=data.get("timeout", 0),
            verbose=bool(data.get("verbose", False)),
            fallbacks=data.get("fallbacks", data.get("candidates", ())),
        )

    @classmethod
    def from_json_text(cls, text: str) -> "PlayRequest":
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise ValueError(f"Invalid JSON input: {exc}") from exc
        return cls.from_json(data)

    @classmethod
    def from_json_file(cls, path: str) -> "PlayRequest":
        if path == "-":
            import sys
            return cls.from_json_text(sys.stdin.read())
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise ValueError(f"Could not read JSON input: {exc}") from exc
        return cls.from_json_text(text)
