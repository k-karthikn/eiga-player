"""Registry of the media players eiga-player can hand a URL to.

This module is data plus capability rules only. Finding the executable and
building its command line lives in :mod:`eiga_player.backends`, so that nothing
here needs to import a process or a filesystem.

Each entry declares which request metadata the player can actually send. That
one table replaces the old hard-coded rules ("VLC cannot carry cookies", "mpv is
the only yt-dlp player") with a single check.
"""

from __future__ import annotations

from dataclasses import dataclass

# Metadata a request may carry that a player has to be able to send.
COOKIES = "cookies"
REFERER = "referer"
USER_AGENT = "user-agent"
HEADERS = "headers"

# Headers that have a dedicated command-line option on most players. Everything
# else has to travel as a generic header line.
DEDICATED_HEADERS = frozenset({"user-agent", "referer", "cookie"})

# Pseudo-targets that are not external programs.
AUTO = "auto"
BROWSER = "browser"


@dataclass(frozen=True)
class PlayerSpec:
    """One external player: how to find it and what it can send."""

    key: str
    name: str
    executables: tuple[str, ...]
    # Static arguments used only by the generic command builder. mpv and VLC
    # keep their dedicated builders because their flags need more than a list.
    args: tuple[str, ...] = ()
    referer_flag: str | None = None
    user_agent_flag: str | None = None
    headers_flag: str | None = None
    header_separator: str = ","
    cookies: bool = False
    env_override: str = ""
    ytdl: bool = False
    # Lower sorts first. VLC keeps today's default order; mpv is next.
    priority: int = 30

    @property
    def carries(self) -> frozenset[str]:
        """The request metadata this player can send."""
        supported = set()
        if self.referer_flag:
            supported.add(REFERER)
        if self.user_agent_flag:
            supported.add(USER_AGENT)
        if self.headers_flag:
            supported.add(HEADERS)
        if self.cookies:
            supported.add(COOKIES)
        return frozenset(supported)


PLAYERS: tuple[PlayerSpec, ...] = (
    # First-class: dedicated command builders, reliable failure detection.
    PlayerSpec(
        key="vlc",
        name="VLC",
        executables=("vlc",),
        referer_flag="--http-referrer={value}",
        user_agent_flag="--http-user-agent={value}",
        env_override="EIGA_VLC",
        priority=10,
    ),
    PlayerSpec(
        key="mpv",
        name="mpv",
        executables=("mpv",),
        referer_flag="--referrer={value}",
        user_agent_flag="--user-agent={value}",
        headers_flag="--http-header-fields={value}",
        header_separator=",",
        cookies=True,
        env_override="EIGA_MPV",
        ytdl=True,
        priority=20,
    ),
    # Generic: detected and driven on a best-effort basis. They are listed in the
    # chooser, but a clean exit is the only signal we trust from them.
    PlayerSpec(
        key="mplayer",
        name="MPlayer",
        executables=("mplayer",),
        args=("-really-quiet",),
        referer_flag="-referrer={value}",
        user_agent_flag="-user-agent={value}",
        env_override="EIGA_MPLAYER",
        priority=40,
    ),
    PlayerSpec(
        key="ffplay",
        name="FFplay",
        executables=("ffplay",),
        args=("-autoexit", "-loglevel", "error"),
        user_agent_flag="-user_agent={value}",
        headers_flag="-headers={value}",
        header_separator="\r\n",
        cookies=True,
        env_override="EIGA_FFPLAY",
        priority=45,
    ),
    PlayerSpec(
        key="gst-play",
        name="GStreamer play",
        executables=("gst-play-1.0",),
        args=("-q",),
        env_override="EIGA_GST_PLAY",
        priority=50,
    ),
    PlayerSpec(
        key="smplayer",
        name="SMPlayer",
        executables=("smplayer",),
        env_override="EIGA_SMPLAYER",
        priority=55,
    ),
    PlayerSpec(
        key="celluloid",
        name="Celluloid",
        executables=("celluloid",),
        env_override="EIGA_CELLULOID",
        priority=60,
    ),
    PlayerSpec(
        key="haruna",
        name="Haruna",
        executables=("haruna",),
        env_override="EIGA_HARUNA",
        priority=65,
    ),
    PlayerSpec(
        key="totem",
        name="Totem",
        executables=("totem",),
        env_override="EIGA_TOTEM",
        priority=70,
    ),
    PlayerSpec(
        key="parole",
        name="Parole",
        executables=("parole",),
        env_override="EIGA_PAROLE",
        priority=75,
    ),
    PlayerSpec(
        key="dragonplayer",
        name="Dragon Player",
        executables=("dragonplayer", "dragon"),
        env_override="EIGA_DRAGON",
        priority=80,
    ),
    # Windows and macOS entries stay in the shared registry; detection simply
    # fails on the platforms where the program does not exist.
    PlayerSpec(
        key="potplayer",
        name="PotPlayer",
        executables=("PotPlayerMini64", "PotPlayerMini", "potplayermini64"),
        env_override="EIGA_POTPLAYER",
        priority=85,
    ),
    PlayerSpec(
        key="mpc-hc",
        name="MPC-HC",
        executables=("mpc-hc64", "mpc-hc"),
        env_override="EIGA_MPC_HC",
        priority=90,
    ),
    PlayerSpec(
        key="wmplayer",
        name="Windows Media Player",
        executables=("wmplayer",),
        env_override="EIGA_WMPLAYER",
        priority=95,
    ),
    PlayerSpec(
        key="iina",
        name="IINA",
        executables=("iina",),
        args=("--no-stdin",),
        env_override="EIGA_IINA",
        priority=100,
    ),
)

BY_KEY: dict[str, PlayerSpec] = {spec.key: spec for spec in PLAYERS}

PLAYER_KEYS = frozenset(BY_KEY)
TARGET_KEYS = PLAYER_KEYS | {AUTO, BROWSER}


def get(key: str) -> PlayerSpec:
    """Return the registry entry for ``key`` (the caller validated it)."""
    return BY_KEY[key]


def display_names() -> str:
    """A comma-separated list for help text and error messages."""
    return ", ".join(spec.key for spec in PLAYERS)


def required(request) -> frozenset[str]:
    """Which metadata this request needs the player to be able to send."""
    names = {name.lower() for name in request.header_dict}
    needs = set()
    if "cookie" in names:
        needs.add(COOKIES)
    if "referer" in names:
        needs.add(REFERER)
    if "user-agent" in names:
        needs.add(USER_AGENT)
    if any(name not in DEDICATED_HEADERS for name in names):
        needs.add(HEADERS)
    return frozenset(needs)


def missing(spec: PlayerSpec, request) -> frozenset[str]:
    """What the request needs but this player cannot send."""
    return required(request) - spec.carries
