"""Persisted user preference: the default player.

The file is deliberately one flat key so it stays readable and editable by hand:

    # ~/.config/eiga-player/config.toml
    default_player = "mpv"

A tiny hand-written parser is used instead of ``tomllib`` so the same code path
runs on Python 3.10, which this project still supports.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

APP_NAME = "eiga-player"
DEFAULT_KEY = "default_player"

# `key = "value"` or `key = value`, ignoring comments and surrounding spaces.
_ASSIGNMENT = re.compile(r'^\s*([A-Za-z0-9_-]+)\s*=\s*"?([^"#\r\n]*)"?\s*$')
# A comment starts at `#` unless it is the first character of a value.
_COMMENT = re.compile(r"(?:^|\s)#.*$")


def config_path() -> Path:
    """Where the preference file lives, honouring the usual OS conventions."""
    override = os.environ.get("EIGA_CONFIG", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_NAME / "config.toml"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_NAME / "config.toml"


def read_text(path: Path | None = None) -> str:
    """Return the raw file contents, or an empty string when absent."""
    path = config_path() if path is None else path
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def parse(text: str) -> dict[str, str]:
    """Parse the small ``key = value`` subset this project owns."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        match = _ASSIGNMENT.match(_COMMENT.sub("", line))
        if match:
            values[match.group(1)] = match.group(2).strip()
    return values


def load(path: Path | None = None) -> dict[str, str]:
    """Read the saved preferences; an unreadable file means "no preferences"."""
    return parse(read_text(path))


def default_player(path: Path | None = None) -> str:
    """The saved default player key, or an empty string when nothing is saved."""
    return load(path).get(DEFAULT_KEY, "")


def set_default_player(key: str | None, path: Path | None = None) -> Path:
    """Save ``key``, or remove the preference when ``key`` is None or empty.

    Raises OSError when the directory cannot be written; callers report it.
    """
    path = config_path() if path is None else path
    values = load(path)
    if key:
        values[DEFAULT_KEY] = key
    else:
        values.pop(DEFAULT_KEY, None)
    if not values:
        path.unlink(missing_ok=True)
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f'{name} = "{value}"\n' for name, value in sorted(values.items()))
    # Write beside the target and rename, so a crash cannot truncate the file.
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(body, encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise
    return path


def describe(path: Path | None = None) -> str:
    """A human-readable dump for ``--show-config``."""
    path = config_path() if path is None else path
    values = load(path)
    lines = [f"Config file: {path}"]
    if not values:
        lines.append("(nothing saved; eiga-player asks on the first run)")
    for name, value in sorted(values.items()):
        lines.append(f"{name} = {value}")
    return "\n".join(lines)
