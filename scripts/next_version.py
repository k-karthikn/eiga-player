#!/usr/bin/env python3
"""Resolve the next release version without fragile shell parsing.

The release workflow passes the source version, the latest published release
tag and every existing ``v*`` tag. An explicitly requested version is used as
is, but never silently replaces an existing tag.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PLAIN_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
MAX_ATTEMPTS = 100


def bare(tag: str) -> str:
    """Drop a leading ``v`` from a tag name."""
    return tag[1:] if tag.startswith("v") else tag


def plain(version: str) -> tuple[int, int, int] | None:
    """Return the numeric release parts, or None for a prerelease version."""
    match = PLAIN_SEMVER.fullmatch(version)
    if match is None:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def release_base(version: str) -> str:
    """Strip prerelease/build suffixes (``1.2.3-rc1`` -> ``1.2.3``)."""
    return version.split("-", 1)[0].split("+", 1)[0]


def bump_patch(version: str) -> str:
    """Return the next patch release of a plain semantic version."""
    parts = plain(release_base(version))
    if parts is None:
        raise ValueError(f"Cannot bump non-release version: {version!r}")
    major, minor, patch = parts
    return f"{major}.{minor}.{patch + 1}"


def read_tags(path: Path | None) -> set[str]:
    """Read ``v*`` tags, one per line, stripping blanks and the ``v`` prefix."""
    if path is None:
        return set()
    tags: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        tag = line.strip()
        if tag:
            tags.add(bare(tag))
    return tags


def resolve(source: str, latest_release: str | None,
            existing_tags: set[str], requested: str | None = None) -> str:
    """Pick the release version, never reusing an existing tag."""
    source = bare(source.strip())
    existing_tags = {bare(tag.strip()) for tag in existing_tags if tag.strip()}
    if not SEMVER.fullmatch(source):
        raise ValueError(f"Invalid source version: {source!r}")

    if requested:
        requested = bare(requested.strip())
        if not SEMVER.fullmatch(requested):
            raise ValueError(f"Invalid requested version: {requested!r}")
        if requested in existing_tags:
            raise ValueError(
                f"Version {requested} already has tag v{requested}; "
                "run the release workflow on that tag to rebuild it")
        return requested

    latest = bare(latest_release.strip()) if latest_release else ""
    numeric_bases = [plain(release_base(tag)) for tag in existing_tags]
    if plain(release_base(latest)) is not None:
        numeric_bases.append(plain(release_base(latest)))
    known = [base for base in numeric_bases if base is not None]

    source_plain = plain(release_base(source))
    if not known:
        version = source
    else:
        baseline = max(known)
        # Keep a deliberate source bump (and prereleases such as 0.3.0-rc1),
        # otherwise bump past the highest release or tag, including orphan tags.
        plain_source = plain(source) is not None
        if (source_plain is not None and source not in existing_tags
                and (source_plain > baseline
                     or (source_plain == baseline and plain_source))):
            version = source
        else:
            version = bump_patch(".".join(str(part) for part in baseline))

    # Orphan tags (a tag without a release) must be skipped too, otherwise the
    # tag push would fail or silently reuse an old source tree.
    if plain(release_base(version)) is None:
        if version in existing_tags:
            raise ValueError(
                f"Version {version} already has tag v{version}; "
                "bump the source version or request another version")
        return version

    for _ in range(MAX_ATTEMPTS):
        if version not in existing_tags:
            return version
        version = bump_patch(version)
    raise ValueError("Could not find a free patch version; check existing tags")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True,
                        help="Version declared in pyproject.toml")
    parser.add_argument("--latest-release", default="",
                        help="Latest published release tag (vX.Y.Z)")
    parser.add_argument("--tags-file", type=Path,
                        help="File with one existing v* tag per line")
    parser.add_argument("--requested", default="",
                        help="Exact version to release instead of auto-bumping")
    args = parser.parse_args(argv)
    try:
        version = resolve(args.source, args.latest_release,
                          read_tags(args.tags_file), args.requested)
    except (OSError, ValueError) as exc:
        print(f"next_version.py: {exc}", file=sys.stderr)
        return 2
    print(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
