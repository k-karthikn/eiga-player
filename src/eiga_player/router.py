"""The playback decision chain."""

from __future__ import annotations

from dataclasses import replace

from . import backends, browser, preflight, torrent, webview_player
from .models import PlayRequest


def _status(message: str) -> None:
    print(f"[eiga-player] {message}", flush=True)


def _has_unsupported_vlc_headers(request: PlayRequest) -> bool:
    """Whether the request carries metadata VLC cannot send on the command line."""
    headers = request.header_dict
    extra = set(headers) - {"User-Agent", "Referer"}
    return bool(request.cookies or extra)


def _route_media(request: PlayRequest, *, browser_fallback: bool) -> bool:
    """Play direct media/HLS with the selected player strategy.

    Default (auto): playable streams open in VLC only. mpv is used only when VLC
    is unavailable. When VLC is present, its exit (including intentional close)
    is treated as the end of the attempt to avoid reopening in another player.
    Requests that need cookies/custom headers use mpv by default because VLC
    cannot send them. Explicit --vlc/--mpv always use that player only.
    """
    forced = request.player
    needs_headers = _has_unsupported_vlc_headers(request)

    if forced == "vlc":
        if needs_headers:
            _status("VLC selected, but cookies/custom headers cannot be sent by VLC; trying anyway.")
        vlc = backends.run_vlc(request)
        if vlc.success:
            return True
        if vlc.reason == "vlc is not installed":
            return False
        _status("VLC finished/closed; not falling back to another player.")
        return True

    if forced == "mpv":
        mpv = backends.run_mpv(request)
        if mpv.success:
            return True
        if mpv.reason == "mpv is not installed":
            return False
        return False

    # auto
    if needs_headers:
        _status("Cookies or custom headers need mpv; using mpv.")
        mpv = backends.run_mpv(request)
        if mpv.success:
            return True
        if mpv.reason == "mpv is not installed":
            _status("mpv is not available.")
            return _route_media_fallback(request, browser_fallback=browser_fallback)
        _status("mpv could not play it.")
        return False

    vlc = backends.find_executable("vlc", "EIGA_VLC")
    if vlc is None:
        _status("VLC is not available; trying mpv.")
        mpv = backends.run_mpv(request)
        if mpv.success:
            return True
        if mpv.reason == "mpv is not installed":
            _status("mpv is not available.")
        else:
            _status("mpv could not play it.")
        # When VLC is missing, keep last-resort fallbacks so the URL can still play.
        return _route_media_fallback(request, browser_fallback=browser_fallback)

    outcome = backends.run_vlc(request)
    if outcome.success:
        return True
    # Intentional close or VLC playback failure: do not reopen in mpv/webview.
    _status("VLC finished/closed; not falling back to another player.")
    return True


def _route_media_fallback(request: PlayRequest, *, browser_fallback: bool) -> bool:
    """Last-resort fallback used only when no selected media player is available."""
    native_window = webview_player.webview_available()
    if native_window:
        _status("Starting the player window.")
        if webview_player.WebviewPlayer(request).play():
            return True
        _status("Webview player failed; using browser fallback." if browser_fallback
                else "Webview player failed; trying the next candidate.")
    elif browser_fallback:
        _status("Native player window unavailable; using browser fallback.")

    if not browser_fallback:
        return False
    return browser.BrowserPlayer(request).serve()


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
        return _route_media(request, browser_fallback=browser_fallback)

    player_request = replace(request, kind="stream") if is_page else request
    native_window = webview_player.webview_available()
    if native_window:
        _status("Embed/stream page: starting the player window.")
        if webview_player.WebviewPlayer(player_request).play():
            return True
        _status("Webview player failed; using browser fallback." if browser_fallback
                else "Webview player failed; trying the next candidate.")
    elif browser_fallback:
        _status("Native player window unavailable; using browser fallback.")

    if not browser_fallback:
        return False
    return browser.open_page(request)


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
        if request.player == "vlc":
            _status("YouTube link: using VLC as requested.")
            vlc = backends.run_vlc(request)
            if vlc.success:
                return True
            if vlc.reason == "vlc is not installed":
                return False
            _status("VLC finished/closed; not falling back to another player.")
            return True
        _status("YouTube link: using mpv.")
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
