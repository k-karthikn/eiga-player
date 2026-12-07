"""Command-line and JSON input parsing for eiga-player."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace

from . import __version__, detach
from .models import PLAY_FLAG, YTDLP_FLAG, PlayRequest
from .router import route


def _run_bundled_ytdlp(arguments: list[str]) -> int:
    """Internal entry point used by the one-file binary's yt-dlp shim."""
    from yt_dlp import main
    return int(main(arguments))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eiga-player",
        description="Play any URL with VLC/mpv, or a dedicated player window when they fail.",
    )
    parser.add_argument("url", nargs="?", help="URL to play")
    parser.add_argument("--json", metavar="PATH",
                        help="Read the request from a JSON file, or '-' for stdin")
    parser.add_argument("--title", help="Display title")
    parser.add_argument("--referer", help="Source page URL")
    parser.add_argument("--header", action="append", default=[], metavar="NAME: VALUE",
                        help="Extra HTTP header (repeatable)")
    parser.add_argument("--cookies", help="Cookie header for the media request")
    parser.add_argument("--fallback", action="append", default=[], metavar="URL",
                        help="Alternate URL to try if the previous one fails (repeatable)")
    parser.add_argument("--kind", choices=("media", "stream", "magnet"),
                        help="URL kind: media file, stream page or magnet link")
    player = parser.add_mutually_exclusive_group()
    player.add_argument("--vlc", action="store_const", const="vlc", dest="player",
                        help="Use VLC for media playback")
    player.add_argument("--mpv", action="store_const", const="mpv", dest="player",
                        help="Use mpv for media playback")
    parser.add_argument("--timeout", type=int, metavar="SECONDS",
                        help="Auto-close the player window after N seconds; 0 = wait for close")
    parser.add_argument("--verbose", action="store_true",
                        help="Show proxy request logs")
    parser.add_argument("--no-detach", action="store_true",
                        help="Wait here for the player to close (default: background it)")
    parser.add_argument("--detach", action="store_true",
                        help="Run playback in a detached background process (default)")
    parser.add_argument("--version", action="version", version=f"eiga-player {__version__}")
    return parser


def _headers(items: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in items:
        if ":" not in item:
            raise ValueError(f"Invalid --header {item!r}; use 'Name: value'.")
        key, value = item.split(":", 1)
        key, value = key.strip(), value.strip()
        if not key:
            raise ValueError("A header needs a non-empty name.")
        result[key] = value
    return result


def _build_request(args: argparse.Namespace) -> PlayRequest:
    extra = _headers(args.header)

    if args.json is not None:
        base = PlayRequest.from_json_file(args.json)
        overrides: dict[str, object] = {}
        if args.title is not None:
            overrides["title"] = args.title
        if args.referer is not None:
            overrides["referer"] = args.referer
        if extra:
            overrides["headers"] = {**base.headers, **extra}
        if args.cookies is not None:
            overrides["cookies"] = args.cookies
        if args.kind is not None:
            overrides["kind"] = args.kind
        if args.player is not None:
            overrides["player"] = args.player
        if args.timeout is not None:
            overrides["timeout"] = args.timeout
        if args.verbose:
            overrides["verbose"] = True
        if args.fallback:
            overrides["fallbacks"] = (*base.fallbacks, *args.fallback)
        return replace(base, **overrides)

    if not args.url:
        raise ValueError("Pass a final URL or --json input. See --help.")
    return PlayRequest(
        url=args.url,
        title=args.title or "Movie",
        referer=args.referer or "",
        headers=extra,
        cookies=args.cookies or "",
        kind=args.kind or "media",
        player=args.player or "auto",
        timeout=0 if args.timeout is None else args.timeout,
        verbose=args.verbose,
        fallbacks=tuple(args.fallback),
    )


def build_request(argv: list[str] | None = None) -> PlayRequest:
    return _build_request(build_parser().parse_args(argv))


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == YTDLP_FLAG:
        return _run_bundled_ytdlp(arguments[1:])
    if arguments and arguments[0] == PLAY_FLAG:
        return detach.serve()
    args = build_parser().parse_args(arguments)
    try:
        request = _build_request(args)
    except ValueError as exc:
        print(f"eiga-player: {exc}", file=sys.stderr)
        return 2
    if not args.no_detach:
        return 0 if detach.spawn(request) else 1
    try:
        played = route(request)
    except KeyboardInterrupt:
        print("\n[eiga-player] Interrupted.", file=sys.stderr)
        return 130
    return 0 if played else 1
