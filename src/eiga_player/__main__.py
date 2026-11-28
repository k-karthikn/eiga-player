"""Allow ``python -m eiga_player`` as well as the installed console script."""

from eiga_player.cli import main


raise SystemExit(main())
