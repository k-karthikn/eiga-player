"""Decide which target should play a request, and optionally ask the user.

The resolver is the single place where the four sources of truth meet:

1. an explicit ``--player`` / ``--vlc`` / ``--mpv`` for this run,
2. a saved ``default_player`` from :mod:`eiga_player.config`,
3. what is installed and able to send the request's metadata,
4. the interactive menu, when nothing above decided.

The router never calls the interactive path, so the library API stays free of
terminal I/O; only the CLI asks.
"""

from __future__ import annotations

import os
import sys

from . import backends, players

AUTO = players.AUTO
BROWSER = players.BROWSER


class ChoiceError(ValueError):
    """No target can satisfy an explicit player request."""


def label(key: str) -> str:
    """A display name for a target key."""
    if key == BROWSER:
        return "Browser"
    return players.get(key).name


def candidates(request) -> list[str]:
    """Ordered targets that could play this request on this machine.

    This never touches the network: only the URL shape, the request metadata and
    which programs are installed.
    """
    if request.is_youtube:
        # The bundled yt-dlp shim only exists for mpv; a browser plays YouTube
        # natively, so it is the honest fallback when mpv is absent.
        if backends.find_player(players.get("mpv")) is not None:
            return ["mpv"]
        return [BROWSER]
    if request.is_page:
        return [BROWSER]
    return [spec.key for spec in backends.available(request)] + [BROWSER]


def _warn(message: str) -> None:
    print(f"[eiga-player] {message}", file=sys.stderr, flush=True)


def _accept(forced: str, request, *, interactive: bool, ask) -> str:
    """Validate an explicit choice, asking again when it cannot work."""
    if forced == BROWSER:
        return BROWSER
    spec = players.get(forced)
    if backends.find_player(spec) is None:
        return _reject(f"{spec.name} is not installed.", request,
                       interactive=interactive, ask=ask)
    unable = players.missing(spec, request)
    if unable:
        return _reject(
            f"{spec.name} cannot send {', '.join(sorted(unable))} for this URL.",
            request, interactive=interactive, ask=ask)
    return forced


def _reject(message: str, request, *, interactive: bool, ask) -> str:
    options = [key for key in candidates(request) if key != AUTO]
    if interactive and ask is not None and options:
        _warn(message + " Choose another player:")
        choice = ask(options, request, "")
        if choice:
            return choice
    raise ChoiceError(message + " Available: " + (", ".join(options) or "none"))


def resolve(request, *, default_player: str = "", interactive: bool = False,
            ask=None, force_ask: bool = False) -> str:
    """Return the target key that should play ``request``."""
    if request.player != AUTO:
        return _accept(request.player, request, interactive=interactive, ask=ask)

    options = candidates(request)
    if not options:  # only possible when no player is installed at all
        return BROWSER
    if len(options) == 1:
        return options[0]

    saved = default_player
    if saved and not force_ask:
        if saved in options:
            return saved
        if saved in players.PLAYER_KEYS or saved == BROWSER:
            _warn(f"Saved default player {label(saved)!r} cannot play this URL; "
                  "using another one.")
        else:
            _warn(f"Saved default player {saved!r} is unknown; ignoring it.")

    if interactive and ask is not None:
        choice = ask(options, request, saved if saved in options else "")
        if choice:
            return choice

    return options[0]


# --- terminal menu -------------------------------------------------------

def _tty_path() -> str:
    return "CONIN$" if os.name == "nt" else "/dev/tty"


def can_prompt() -> bool:
    """Whether an answer could be read from a terminal of some kind."""
    try:
        if sys.stdin.isatty():
            return True
    except (AttributeError, ValueError):
        pass
    try:
        with open(_tty_path(), "r", encoding="utf-8", errors="replace"):
            return True
    except OSError:
        return False


def _answer(prompt: str) -> str | None:
    """Read one line from stdin, or from the controlling terminal."""
    try:
        if sys.stdin.isatty():
            sys.stdout.write(prompt)
            sys.stdout.flush()
            line = sys.stdin.readline()
            return line if line else None
    except (AttributeError, ValueError):
        pass
    try:
        with open(_tty_path(), "r+", encoding="utf-8", errors="replace") as handle:
            handle.write(prompt)
            handle.flush()
            line = handle.readline()
            return line or None
    except OSError:
        return None


def terminal_prompt(options: list[str], request, default_key: str) -> str | None:
    """Ask the user to pick one of ``options``; None means "no answer"."""
    print(f'[eiga-player] Choose a player for "{request.title}":')
    for index, key in enumerate(options, 1):
        marker = "  (default)" if key == default_key else ""
        print(f"  {index}) {label(key)}{marker}")
    default_hint = f"Enter = {label(default_key)}" if default_key else "Enter = 1"
    prompt = f"{default_hint}, 1-{len(options)} to choose, q to cancel: "
    answer = _answer(prompt)
    if answer is None:
        return None
    answer = answer.strip().lower()
    if answer in {"q", "quit", "cancel"}:
        return None
    if not answer:
        return default_key or options[0]
    if answer.isdigit() and 1 <= int(answer) <= len(options):
        return options[int(answer) - 1]
    if answer in options:
        return answer
    _warn(f"Unknown choice: {answer}")
    return None


__all__ = [
    "AUTO", "BROWSER", "ChoiceError", "candidates", "can_prompt", "label",
    "resolve", "terminal_prompt",
]
