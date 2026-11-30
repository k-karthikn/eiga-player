#!/usr/bin/env python3
"""Set the version in pyproject.toml and eiga_player.__version__ (release builds)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")

DECLARATIONS = (
    ("pyproject.toml", r'(?m)^version = "[^"]*"$', 'version = "{}"'),
    ("src/eiga_player/__init__.py", r'(?m)^__version__ = "[^"]*"$', '__version__ = "{}"'),
    ("uv.lock", r'(?m)^name = "eiga-player"\nversion = "[^"]*"$',
     'name = "eiga-player"\nversion = "{}"'),
)


def set_version(version: str, root: Path) -> None:
    """Update both version declarations; fail loudly if either is missing."""
    if not SEMVER.fullmatch(version):
        raise ValueError(f"Invalid semantic version: {version!r}")
    for relative, pattern, template in DECLARATIONS:
        path = root / relative
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"Version declaration file is missing: {path}") from exc
        updated, count = re.subn(pattern, template.format(version), text, count=1)
        if count != 1:
            raise RuntimeError(f"Version declaration not found in {path}")
        path.write_text(updated, encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: set_version.py VERSION", file=sys.stderr)
        return 2
    root = Path(__file__).resolve().parent.parent
    try:
        set_version(argv[0], root)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"set_version.py: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
