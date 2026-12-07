"""Dual-purpose URL player: importable library and standalone CLI/binary.

The CLI-specific parsing, exit codes and yt-dlp shim live in :mod:`eiga_player.cli`
and :mod:`eiga_player.main`. Importing this package only exposes the library API;
``play``/``route`` return a bool and never call ``sys.exit()``.
"""

from .models import PlayRequest
from .router import route
from .router import route as play

__version__ = "0.2.10"

__all__ = ["PlayRequest", "play", "route", "__version__"]
