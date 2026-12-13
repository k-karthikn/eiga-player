"""The playback decision chain.

The router is deliberately non-interactive: it plays the target it is given, or
resolves one from what is installed. Only :mod:`eiga_player.choose` knows how to
ask the user, and only the CLI calls that path.
"""

from __future__ import annotations

from dataclasses import replace

from . import backends, browser, choose, players, preflight, torrent
from .models import PlayRequest


def _status(message: str) -> None:
    print(f"[eiga-player] {message}", flush=True)


def _route_torrent(request: PlayRequest) -> bool:
    """Stream a magnet/.torrent locally, then use the normal player rules."""
    try:
        with torrent.open_stream(request) as stream:
            local = replace(request, url=stream.url, kind="media", referer="",
                            headers={}, cookies="", fallbacks=())
            target = choose.resolve(local, interactive=False)
            if _play(local, target):
                return True
            _status("Local torrent stream could not play; using the OS torrent handler.")
            return backends.open_torrent(request.url)
    except (torrent.TorrentError, OSError) as exc:
        _status(f"Torrent playback failed: {exc}; using the OS torrent handler.")
        return backends.open_torrent(request.url)


def _play(request: PlayRequest, target: str, *, page: bool | None = None) -> bool:
    """Hand the URL to one already-chosen target."""
    if page is None:
        page = request.is_page
    if target == choose.BROWSER:
        if page:
            return browser.open_page(request)
        _status("Starting the browser player.")
        return browser.BrowserPlayer(request).serve()

    spec = players.get(target)
    outcome = backends.run_player(spec, request)
    if outcome.success:
        return True
    if outcome.reason == f"{spec.key} is not installed":
        _status(f"{spec.name} is no longer available; using the browser.")
        return _play(request, choose.BROWSER, page=page)
    _status(f"{spec.name} could not play it. Choose another with --player NAME, "
            "or save one with --default-player NAME.")
    return False


def _page_alive(request: PlayRequest, *, final: bool, verified: bool) -> bool:
    """Skip an unreachable page before it reaches the browser.

    A browser handoff cannot report an in-page failure, so this is the last place
    where a dead candidate can still be detected and skipped.
    """
    if final or verified:
        return True
    result = preflight.probe(request)
    if result.ok:
        return True
    _status(f"Page candidate unreachable ({result.reason}).")
    return False


def _auto_route(request: PlayRequest, *, final: bool) -> bool:
    """Resolve and play a request that did not carry an explicit player."""
    if request.is_youtube:
        target = choose.resolve(request, interactive=False)
        _status(f"YouTube link: using {choose.label(target)}.")
        return _play(request, target)

    if request.is_page:
        _status("Embed/stream page: opening it in your browser.")
        if not _page_alive(request, final=final, verified=False):
            return False
        return _play(request, choose.BROWSER, page=True)

    target = choose.resolve(request, interactive=False)
    _status(f"Playing with {choose.label(target)}.")
    return _play(request, target)


def _route_candidate(request: PlayRequest, *, final: bool) -> bool:
    if request.player != choose.AUTO:
        # An explicit choice is honoured even for a page-shaped URL: the user may
        # know that this "page" is really a media endpoint. The CLI resolves a
        # target before detaching, so this is the path the command line takes.
        return _play(request, request.player)
    return _auto_route(request, final=final)


def route(request: PlayRequest) -> bool:
    """Try the primary URL, then any fallbacks, in order.

    Torrents, magnets and YouTube links keep their single-URL behavior. For
    everything else, only a detectable failure advances to the next candidate.
    """
    if request.is_magnet or request.is_torrent:
        return _route_torrent(request)

    urls = request.candidate_urls
    last = len(urls) - 1
    for index, url in enumerate(urls):
        # Strip the candidate list so each attempt runs the chain once.
        attempt = replace(request, url=url, fallbacks=())
        if _route_candidate(attempt, final=index == last):
            return True
        if index < last:
            _status(f"Candidate {index + 1} failed; trying the next one.")
    return False
