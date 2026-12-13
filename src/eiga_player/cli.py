"""Command-line and JSON input parsing for eiga-player."""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace

from . import __version__, backends, choose, config, detach, players
from .models import PLAY_FLAG, YTDLP_FLAG, PlayRequest
from .router import route


def _run_bundled_ytdlp(arguments: list[str]) -> int:
    """Internal entry point used by the one-file binary's yt-dlp shim."""
    from yt_dlp import main
    return int(main(arguments))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eiga-player",
        description="Play any URL with an installed media player, or in your browser.",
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
    player.add_argument("--player", metavar="NAME", dest="player",
                        choices=("auto", "browser", *sorted(players.PLAYER_KEYS)),
                        help="Use this player for this run (auto, browser or a "
                             "player name); no prompt is shown")
    player.add_argument("--vlc", action="store_const", const="vlc", dest="player",
                        help="Use VLC for media playback")
    player.add_argument("--mpv", action="store_const", const="mpv", dest="player",
                        help="Use mpv for media playback")
    parser.add_argument("--default-player", metavar="NAME",
                        choices=("none", "browser", *sorted(players.PLAYER_KEYS)),
                        help="Save NAME as the default target and exit; 'none' clears it")
    parser.add_argument("--show-config", action="store_true",
                        help="Show the config file and the saved default, then exit")
    asking = parser.add_mutually_exclusive_group()
    asking.add_argument("--ask", action="store_true",
                        help="Always show the menu, even when a default is saved")
    asking.add_argument("--no-ask", action="store_true",
                        help="Never ask; use the saved default or the first player available")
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


def _interactive(args: argparse.Namespace) -> bool:
    """Whether asking the user is both wanted and possible here."""
    if args.no_ask:
        return False
    if args.json is not None:
        # Structured input comes from a script; do not block it on a menu.
        return False
    if os.environ.get("EIGA_NO_PROMPT"):
        return False
    if not choose.can_prompt():
        if args.ask:
            print("[eiga-player] No terminal to ask on; using the normal rules.",
                  file=sys.stderr)
        return False
    return True


def _save_default(key: str) -> int:
    if key == "none":
        try:
            path = config.set_default_player(None)
        except OSError as exc:
            print(f"eiga-player: could not update the config: {exc}", file=sys.stderr)
            return 1
        print(f"[eiga-player] Default player cleared ({path}).")
        return 0
    if key == choose.BROWSER:
        name = "the browser"
    else:
        spec = players.get(key)
        name = f"{spec.name} ({key})"
        if backends.find_player(spec) is None:
            print(f"[eiga-player] {spec.name} ({key}) is not installed right now; "
                  "saving it anyway and falling back while it is missing.")
    try:
        path = config.set_default_player(key)
    except OSError as exc:
        print(f"eiga-player: could not save the default player: {exc}", file=sys.stderr)
        return 1
    print(f"[eiga-player] Default player: {name} — saved in {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == YTDLP_FLAG:
        return _run_bundled_ytdlp(arguments[1:])
    if arguments and arguments[0] == PLAY_FLAG:
        return detach.serve()

    args = build_parser().parse_args(arguments)
    if args.show_config:
        print(config.describe())
        return 0
    if args.default_player is not None:
        return _save_default(args.default_player)

    try:
        request = _build_request(args)
    except ValueError as exc:
        print(f"eiga-player: {exc}", file=sys.stderr)
        return 2

    try:
        target = choose.resolve(
            request,
            default_player=config.default_player(),
            interactive=_interactive(args),
            ask=choose.terminal_prompt,
            force_ask=args.ask,
        )
    except choose.ChoiceError as exc:
        print(f"eiga-player: {exc}", file=sys.stderr)
        return 2
    if target != request.player:
        request = replace(request, player=target)

    if not args.no_detach:
        return 0 if detach.spawn(request) else 1
    try:
        played = route(request)
    except KeyboardInterrupt:
        print("\n[eiga-player] Interrupted.", file=sys.stderr)
        return 130
    return 0 if played else 1
