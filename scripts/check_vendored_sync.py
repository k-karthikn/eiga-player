#!/usr/bin/env python3
"""Report drift between this package and a vendored copy in eiga-cli.

The check is read-only and skips cleanly when no vendored copy is present, so
it is safe to run in CI and on developer machines that do not use eiga-cli.
"""

from __future__ import annotations

import glob as glob_module
import os
import sys
from pathlib import Path

VENDORED_GLOB = ("../eiga-cli/.venv/lib/python*/site-packages/eiga_player",)


def source_files(root: Path) -> list[Path]:
    source = root / "src" / "eiga_player"
    files = [path for path in source.rglob("*")
             if path.is_file() and "__pycache__" not in path.parts
             and (path.suffix in {".py", ".js"})]
    return sorted(files)


def find_vendored(root: Path) -> Path | None:
    for pattern in VENDORED_GLOB:
        matches = sorted(Path(match) for match in glob_module.glob(str(root / pattern)))
        matches = [path for path in matches if path.is_dir()]
        if matches:
            return matches[0]
    return None


def problems(root: Path, vendored: Path | None = None) -> list[str]:
    vendored = find_vendored(root) if vendored is None else vendored
    if vendored is None:
        return []
    found = []
    source = root / "src" / "eiga_player"
    for path in source_files(root):
        mirror = vendored / path.relative_to(source)
        if not mirror.is_file():
            found.append(f"Vendored copy is missing {mirror.name}")
        elif mirror.read_bytes() != path.read_bytes():
            found.append(f"Vendored copy is stale: {path.relative_to(root).as_posix()}")
    return found


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    arguments = sys.argv[1:]
    strict = ("--strict" in arguments
              or os.environ.get("EIGA_VENDORED_SYNC_STRICT") == "1")
    paths = [Path(item) for item in arguments if not item.startswith("--")]
    try:
        vendored = paths[0] if paths else find_vendored(root)
        if vendored is None:
            print("No vendored eiga_player copy found; skipping sync check.")
            return 0
        found = problems(root, vendored)
    except OSError as exc:
        print(f"Vendored sync check failed: {exc}", file=sys.stderr)
        return 1
    if found:
        stream = sys.stderr if strict else sys.stdout
        print("Vendored copy is out of date:", file=stream)
        for item in found:
            print(f"  {item}", file=stream)
        return 1 if strict else 0
    print(f"Vendored copy matches the source: {vendored}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
