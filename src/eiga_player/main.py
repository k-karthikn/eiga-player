"""PyInstaller entry point for the standalone eiga-player binary.

Lives inside the package so wheels, source checkouts and one-file builds share
one implementation. PyInstaller runs this file as ``__main__`` without a parent
package, hence the absolute fallback import.
"""

if __package__:
    from .cli import main
else:
    from eiga_player.cli import main


def run() -> None:
    """Translate the CLI's return code into a process exit code."""
    raise SystemExit(main())


if __name__ == "__main__":
    run()
