"""Detached playback so the CLI returns while a player keeps running."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .models import PLAY_FLAG, PlayRequest


def payload(request: PlayRequest) -> str:
    """Serialize a request for the internal child process."""
    return json.dumps(asdict(request), ensure_ascii=False)


def child_command() -> list[str]:
    """Return the argv that re-enters this package in internal play mode."""
    if getattr(sys, "frozen", False):
        return [sys.executable, PLAY_FLAG]
    return [sys.executable, "-m", "eiga_player", PLAY_FLAG]


def _log_path() -> str:
    descriptor, path = tempfile.mkstemp(prefix="eiga-player-", suffix=".log")
    os.close(descriptor)
    return path


def child_environment() -> dict[str, str]:
    """Do not let a one-file child reuse the parent's extraction directory."""
    environment = dict(os.environ)
    for key in tuple(environment):
        if key.startswith("_PYI_"):
            del environment[key]
    return environment


def spawn(request: PlayRequest) -> bool:
    """Start a detached child that owns the stream and player; report success."""
    path = _log_path()
    options: dict[str, Any] = {
        "stdin": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "close_fds": True,
        "env": child_environment(),
    }
    if os.name == "nt":
        options["creationflags"] = (subprocess.CREATE_NEW_PROCESS_GROUP
                                    | subprocess.DETACHED_PROCESS)
    else:
        options["start_new_session"] = True
    process = None
    try:
        with open(path, "w", encoding="utf-8") as log:
            process = subprocess.Popen(child_command(), stdout=log, **options)
        assert process.stdin is not None
        process.stdin.write(payload(request).encode("utf-8"))
        process.stdin.close()
    except (OSError, TypeError, ValueError) as exc:
        if process is not None:
            try:
                if process.stdin is not None:
                    process.stdin.close()
            except OSError:
                pass
            try:
                if process.poll() is None:
                    process.terminate()
            except OSError:
                pass
        Path(path).unlink(missing_ok=True)
        print(f"[eiga-player] Could not start background playback: {exc}",
              file=sys.stderr)
        return False
    print(f"[eiga-player] Playback started in the background (PID {process.pid}).",
          flush=True)
    print(f"[eiga-player] Log: {path}", flush=True)
    return True


def serve() -> int:
    """Internal child entry point: read the request from stdin and play it."""
    try:
        request = PlayRequest.from_json_text(sys.stdin.read())
    except (OSError, ValueError) as exc:
        print(f"[eiga-player] Invalid background request: {exc}", file=sys.stderr)
        return 2
    from .router import route  # Imported late so this module stays independent.

    try:
        played = route(request)
    except KeyboardInterrupt:
        return 130
    return 0 if played else 1
