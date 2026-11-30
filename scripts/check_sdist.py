#!/usr/bin/env python3
"""Install a built sdist in a clean venv and smoke-test the installed package."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SMOKE_TEST = """
import eiga_player
from eiga_player.browser_page import hls_script

assert eiga_player.__version__
assert hls_script(), "hls.min.js is missing from the installed package"
print(f"eiga-player {eiga_player.__version__}")
"""


def find_sdist(root: Path) -> Path:
    candidates = sorted((root / "dist").glob("*.tar.gz"))
    if len(candidates) != 1:
        raise RuntimeError(
            f"Expected exactly one sdist in {root / 'dist'}, found {len(candidates)}")
    return candidates[0]


def source_version(root: Path) -> str:
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'(?m)^version = "([^"]+)"$', text)
    if not match:
        raise RuntimeError("Could not read the project version from pyproject.toml")
    return match.group(1)


def check(root: Path | None = None, sdist: Path | None = None) -> str:
    root = Path(root) if root is not None else Path(__file__).resolve().parent.parent
    sdist = Path(sdist) if sdist is not None else find_sdist(root)
    expected = source_version(root)

    with tempfile.TemporaryDirectory(prefix="eiga-player-sdist-") as temporary:
        venv = Path(temporary) / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        python = (venv / "Scripts" / "python.exe" if os.name == "nt"
                  else venv / "bin" / "python")
        # httpx is needed to import the library API. Other dependencies are
        # optional at import time, and installing them would need system GTK
        # headers on Linux; --no-deps keeps this check about the sdist itself.
        subprocess.run([str(python), "-m", "pip", "install", "--quiet",
                        "--disable-pip-version-check", "httpx"], check=True)
        subprocess.run([str(python), "-m", "pip", "install", "--quiet",
                        "--disable-pip-version-check", "--no-deps",
                        str(sdist.resolve())], check=True)
        result = subprocess.run([str(python), "-c", SMOKE_TEST], check=True,
                                capture_output=True, text=True)

    actual = result.stdout.strip()
    if actual != f"eiga-player {expected}":
        raise RuntimeError(f"Installed sdist reports '{actual}'; expected "
                           f"'eiga-player {expected}'")
    return actual


def main() -> int:
    try:
        print(f"Clean install OK: {check()}")
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Sdist check failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
