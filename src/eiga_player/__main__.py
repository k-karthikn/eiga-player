"""Allow ``python -m eiga_player`` as well as the installed console script."""

from .main import run


if __name__ == "__main__":
    run()
