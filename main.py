"""PyInstaller entry point for the standalone eiga-player binary."""

from eiga_player.cli import main


if __name__ == "__main__":
    raise SystemExit(main())
