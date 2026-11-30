#!/usr/bin/env python3
"""Catch drift between the CLI, version declarations and user-facing docs."""

from __future__ import annotations

import re
import sys
from pathlib import Path

REQUIRED_COMMANDS = (
    "python -m unittest discover -s tests",
    "ruff check src tests scripts",
    "check_bundle_modules.py",
    "check_sdist.py",
    "check_docs.py",
    "check_vendored_sync.py",
)


def version_declarations(root: Path) -> dict[str, str]:
    pyproject = re.search(
        r'(?m)^version = "([^"]+)"$',
        (root / "pyproject.toml").read_text(encoding="utf-8"))
    init = re.search(
        r'(?m)^__version__ = "([^"]+)"$',
        (root / "src" / "eiga_player" / "__init__.py").read_text(encoding="utf-8"))
    lock = re.search(
        r'(?m)^name = "eiga-player"\nversion = "([^"]+)"$',
        (root / "uv.lock").read_text(encoding="utf-8"))
    return {
        "pyproject.toml": pyproject.group(1) if pyproject else "(missing)",
        "src/eiga_player/__init__.py": init.group(1) if init else "(missing)",
        "uv.lock": lock.group(1) if lock else "(missing)",
    }


def problems(root: Path) -> list[str]:
    found = []
    versions = version_declarations(root)
    if len(set(versions.values())) != 1:
        found.append(f"Version declarations disagree: {versions}")

    sys.path.insert(0, str(root / "src"))
    try:
        from eiga_player.cli import build_parser
        flags = set(re.findall(r"--[a-z][a-z-]*", build_parser().format_help()))
    finally:
        sys.path.pop(0)

    readme = (root / "README.md").read_text(encoding="utf-8")
    docs = readme + (root / "AGENT.md").read_text(encoding="utf-8")
    for flag in sorted(flags):
        if flag not in readme:
            found.append(f"README.md does not document {flag}")
    for command in REQUIRED_COMMANDS:
        if command not in docs:
            found.append(f"Docs do not mention the required command: {command}")
    if not (root / "LICENSE").is_file():
        found.append("LICENSE is missing")
    return found


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    try:
        found = problems(root)
    except OSError as exc:
        print(f"Documentation check failed: {exc}", file=sys.stderr)
        return 1
    if found:
        print("Documentation drift:", file=sys.stderr)
        for item in found:
            print(f"  {item}", file=sys.stderr)
        return 1
    print("Documentation and version declarations agree.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
