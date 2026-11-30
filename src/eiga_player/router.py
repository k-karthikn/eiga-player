"""The playback decision chain."""

from __future__ import annotations

from dataclasses import replace

from . import backends, browser, preflight, torrent, webview_player
from .models import PlayRequest


def _status(message: str) -> None:
    print(f"[eiga-player] {message}", flush=True)


def _vlc_can_send(request: PlayRequest) -> bool:
    """Whether VLC's command line can carry all of the request's metadata.

    VLC accepts a user agent and referrer, but has no command-line option for
    cookies or arbitrary headers. Sending such a request through VLC would
    silently drop credentials and waste a playback attempt.
    """
    headers = request.header_dict
    extra = set(headers) - {"User-Agent", "Referer"}
    return not request.cookies and not extra


def _route_one(request: PlayRequest, *, browser_fallback: bool = True,
               skip_preflight: bool = False) -> bool:
    """Run the decision chain for one URL."""
    # Embed/watch pages must load as pages in the player window, never as the
    # source of the <video> element in the loopback player page.
    is_page = request.is_page
    if not is_page and not skip_preflight:
        result = preflight.probe(request)
        if result.ok and result.html:
            is_page = True
            _status("Source returned a page; checking for a player window.")
        elif not result.ok:
            _status(f"Preflight could not reach the media ({result.reason}); "
                    "trying players anyway.")

    if not is_page:
        if _vlc_can_send(request):
            vlc = backends.run_vlc(request)
            if vlc.success:
                return True
            _status("VLC could not play it; trying mpv.")
        else:
            _status("Cookies or custom headers need mpv; skipping VLC.")
        mpv = backends.run_mpv(request)
        if mpv.success:
            return True

    player_request = replace(request, kind="stream") if is_page else request
    native_window = webview_player.webview_available()
    if native_window:
        if is_page:
            _status("Embed/stream page: starting the player window.")
        else:
            _status("mpv could not play it; starting the player window.")
        if webview_player.WebviewPlayer(player_request).play():
            return True
        _status("Webview player failed; using browser fallback." if browser_fallback
                else "Webview player failed; trying the next candidate.")
    elif browser_fallback:
        _status("Native player window unavailable; using browser fallback.")

    if not browser_fallback:
        return False
    if is_page:
        return browser.open_page(request)
    return browser.BrowserPlayer(request).serve()


def _route_torrent(request: PlayRequest) -> bool:
    """Stream a magnet/.torrent locally, then use the normal player chain."""
    try:
        with torrent.open_stream(request) as stream:
            local = replace(request, url=stream.url, kind="media", referer="",
                            headers={}, cookies="", fallbacks=())
            if _route_one(local, skip_preflight=True):
                return True
            _status("Local torrent stream could not play; using the OS torrent handler.")
            return backends.open_torrent(request.url)
    except (torrent.TorrentError, OSError) as exc:
        _status(f"Torrent playback failed: {exc}; using the OS torrent handler.")
        return backends.open_torrent(request.url)


def route(request: PlayRequest) -> bool:
    """Try the primary URL, then any fallbacks, in order.

    Torrent, magnet and YouTube requests keep their single-URL behavior. For
    everything else, only a detectable failure advances to the next candidate;
    a normal player-window close counts as success.
    """
    if request.is_magnet or request.is_torrent:
        return _route_torrent(request)

    if request.is_youtube:
        _status("YouTube link: using mpv directly.")
        return backends.run_mpv(request).success

    urls = request.candidate_urls
    last = len(urls) - 1
    for index, url in enumerate(urls):
        # Strip the candidate list so each attempt runs the decision chain once.
        attempt = replace(request, url=url, fallbacks=())
        # A browser handoff cannot report in-page failures, so reserve it for the
        # final candidate when alternates exist.
        played = _route_one(attempt, browser_fallback=(index == last or last == 0))
        if played:
            return True
        if index < last:
            _status(f"Candidate {index + 1} failed; trying the next one.")
    return False
