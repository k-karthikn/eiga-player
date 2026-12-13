#!/usr/bin/env python3
"""Verify built wheel/sdist metadata versions match the expected release version."""

from __future__ import annotations

import glob
import os
import re
import sys
import tarfile
import zipfile

from packaging.version import InvalidVersion, Version


def same_version(actual: str, expected: str) -> bool:
    """Compare versions with PEP 440 rules (0.3.0-rc1 == 0.3.0rc1)."""
    try:
        return Version(actual) == Version(expected)
    except InvalidVersion:
        return actual == expected


def main() -> int:
    expected = os.environ.get("EXPECTED_VERSION")
    if not expected:
        print("EXPECTED_VERSION is required", file=sys.stderr)
        return 2

    wheels = glob.glob("dist/*.whl")
    if len(wheels) != 1:
        print(f"Expected one wheel, found {wheels}", file=sys.stderr)
        return 1
    with zipfile.ZipFile(wheels[0]) as archive:
        metadata = next(name for name in archive.namelist()
                        if name.endswith(".dist-info/METADATA"))
        wheel_text = archive.read(metadata).decode("utf-8")
    wheel_match = re.search(r"(?m)^Version: (.+)$", wheel_text)
    wheel_version = wheel_match.group(1).strip() if wheel_match else "(missing)"
    if not same_version(wheel_version, expected):
        print(f"Wheel version {wheel_version} != {expected}", file=sys.stderr)
        return 1

    sdists = glob.glob("dist/*.tar.gz")
    if len(sdists) != 1:
        print(f"Expected one sdist, found {sdists}", file=sys.stderr)
        return 1
    with tarfile.open(sdists[0]) as archive:
        member = next(item for item in archive.getmembers()
                      if item.name.endswith("/PKG-INFO"))
        source = archive.extractfile(member)
        if source is None:
            print("Could not read PKG-INFO from sdist", file=sys.stderr)
            return 1
        sdist_text = source.read().decode("utf-8")
    sdist_match = re.search(r"(?m)^Version: (.+)$", sdist_text)
    sdist_version = sdist_match.group(1).strip() if sdist_match else "(missing)"
    if not same_version(sdist_version, expected):
        print(f"Sdist version {sdist_version} != {expected}", file=sys.stderr)
        return 1

    print(f"Wheel and sdist version: {expected}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
