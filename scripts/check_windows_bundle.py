#!/usr/bin/env python3
"""Verify the Windows PyInstaller bundle can be loaded by Wine-friendly Python.

This runs in CI after building dist/eiga-player.exe.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PyInstaller.archive.readers import CArchiveReader


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: check_windows_bundle.py EXE PYTHON_DLL", file=sys.stderr)
        return 2

    exe = Path(sys.argv[1])
    python_dll = sys.argv[2]
    data = CArchiveReader(str(exe)).extract(python_dll)
    if data is None:
        print(f"Missing {python_dll} in the bundle", file=sys.stderr)
        return 1
    if b"UPX!" in data[:4096]:
        print(f"{python_dll} is UPX-compressed; Wine cannot load it", file=sys.stderr)
        return 1
    print(f"{python_dll} is not UPX-compressed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
