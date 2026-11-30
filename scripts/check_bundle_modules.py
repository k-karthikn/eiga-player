#!/usr/bin/env python3
"""Fail if a source module would be missing from the PyInstaller bundle."""

from __future__ import annotations

import sys
from pathlib import Path


def expected_modules(root: Path) -> set[str]:
    """Map every source .py file to its importable module name."""
    source = root / "src"
    modules: set[str] = set()
    for path in (source / "eiga_player").rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        parts = list(path.relative_to(source).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        modules.add(".".join(parts))
    return modules


def missing_modules(root: Path) -> set[str]:
    """Modules present in src but not discovered by PyInstaller hooks."""
    from PyInstaller.utils.hooks import collect_submodules

    # Import from the checkout, not from an installed copy of the package.
    sys.path.insert(0, str(root / "src"))
    try:
        collected = set(collect_submodules("eiga_player"))
    finally:
        sys.path.pop(0)
    return expected_modules(root) - collected


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    missing = missing_modules(root)
    if missing:
        print("Modules missing from the bundle:", file=sys.stderr)
        for name in sorted(missing):
            print(f"  {name}", file=sys.stderr)
        return 1
    print(f"PyInstaller will collect all {len(expected_modules(root))} package modules.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
