"""Small reachability check so we do not launch a doomed GUI player."""

from __future__ import annotations

import re
from dataclasses import dataclass

import httpx

from .models import MEDIA_SUFFIXES, PlayRequest


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    html: bool = False
    media: bool = False
    content_type: str = ""
    reason: str = ""


def probe(request: PlayRequest, timeout: float = 5.0) -> ProbeResult:
    """GET a small byte range with the source headers and inspect the response."""
    if request.is_magnet or request.is_youtube:
        return ProbeResult(ok=True)
    headers = dict(request.header_dict)
    headers["Range"] = "bytes=0-1023"
    try:
        with httpx.Client(follow_redirects=True, timeout=timeout) as client:
            response = client.get(request.url, headers=headers)
    except httpx.HTTPError as exc:
        return ProbeResult(ok=False, reason=str(exc).strip() or type(exc).__name__)
    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    ok = response.status_code in {200, 206} or response.is_success
    path = httpx.URL(request.url).path.lower()
    page_path = bool(re.search(r"\.(?:html?|php|aspx?)$", path))
    media_type = (content_type.startswith("video/")
                  or content_type in {"application/octet-stream",
                                      "application/mp4",
                                      "application/vnd.apple.mpegurl"})
    media_path = path.endswith(tuple(MEDIA_SUFFIXES))
    html = "html" in content_type or page_path
    # Many servers send no content-type, or `text/plain`, for HTML pages.
    body = (getattr(response, "content", b"") or b"")[:2048].lower()
    if not media_type and not media_path:
        html = html or b"<!doctype html" in body or b"<html" in body
    media = not html and (media_type or media_path)
    return ProbeResult(ok=ok, html=html, media=media,
                       content_type=content_type,
                       reason="" if ok else f"HTTP {response.status_code}")
