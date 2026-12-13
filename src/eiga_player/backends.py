"""Executable discovery, VLC/mpv invocation and OS handoff."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from . import players
from .models import YTDLP_FLAG, PlayRequest


FAILURE_PATTERNS = (
    "403", "404", "access error", "failed to open", "cannot open",
    "connection failed", "no suitable decoder", "unknown option",
    "unable to open", "not supported", "error while decoding",
)

# These messages are deterministic playback failures, even when a player takes
# a while to print them (for example after waiting on a slow HTTP response).
FATAL_OUTPUT_PATTERNS = (
    "could not open", "moov atom not found", "demux error", "demuxer error",
    "http 503", "503 service unavailable", "failed to recognize file format",
    "unrecognized file format", "invalid data found when processing input",
)

# A slow torrent piece keeps a Range request open. Give players enough time to
# wait for it instead of dropping the connection while the swarm catches up.
NETWORK_WAIT_SECONDS = 300

RELATIVE_PATHS = {
    "vlc": (("VideoLAN", "VLC", "vlc.exe"), ("VLC", "vlc.exe"),
            ("vlc.exe",), ("vlc",), ("bin", "vlc")),
    "mpv": (("mpv", "mpv.exe"), ("mpv.exe",), ("mpv",), ("bin", "mpv")),
    "yt-dlp": (("yt-dlp.exe",), ("yt-dlp",), ("bin", "yt-dlp")),
}


@dataclass(frozen=True)
class RunOutcome:
    success: bool
    returncode: int | None = None
    output: str = ""
    elapsed: float = 0.0
    reason: str = ""


def _is_executable(path: Path) -> bool:
    return path.is_file() and os.access(str(path), os.X_OK)


def _search_roots() -> list[Path]:
    roots: list[Path] = []
    if os.name == "nt":
        for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA", "APPDATA"):
            value = os.environ.get(name)
            if value:
                roots.append(Path(value))
    else:
        for value in ("/usr/bin", "/usr/local/bin", "/bin", "/opt/homebrew/bin",
                      "/snap/bin", "/flatpak/exports/bin", "~/.local/bin"):
            roots.append(Path(value).expanduser())
        prefix = os.environ.get("PREFIX")
        if prefix:
            roots.append(Path(prefix) / "bin")
    roots.append(Path.home())
    return list(dict.fromkeys(roots))


def find_executable(name: str, override_env: str,
                    extra_paths: tuple[str, ...] = ()) -> str | None:
    """Find a player on PATH, via an override, or in common install locations."""
    override = os.environ.get(override_env, "").strip()
    if override:
        path = Path(override).expanduser()
        if _is_executable(path):
            return str(path)
        found = shutil.which(override)
        if found:
            return found
    found = shutil.which(name)
    if found:
        return found
    for raw in (*extra_paths, *(str(root) for root in _search_roots())):
        base = Path(raw).expanduser()
        for parts in RELATIVE_PATHS.get(name, ((name,),)):
            candidate = base.joinpath(*parts)
            if _is_executable(candidate):
                return str(candidate)
    return None


def find_player(spec: players.PlayerSpec) -> str | None:
    """Locate one registry entry's executable on this machine."""
    name, *aliases = spec.executables
    return find_executable(name, spec.env_override, tuple(aliases))


def available(request: PlayRequest) -> list[players.PlayerSpec]:
    """Installed players that can carry everything this request needs."""
    found = [
        spec for spec in players.PLAYERS
        if not players.missing(spec, request) and find_player(spec) is not None
    ]
    return sorted(found, key=lambda spec: (spec.priority, players.PLAYERS.index(spec)))


def vlc_command(executable: str, request: PlayRequest) -> list[str]:
    command = [executable, "--play-and-exit", "--no-one-instance",
               "--no-loop", "--no-repeat", "--no-video-title-show",
               "--http-reconnect"]
    user_agent = request.header_dict.get("User-Agent", "eiga-player/0.1")
    command.append(f"--http-user-agent={user_agent}")
    if request.referer:
        command.append(f"--http-referrer={request.referer}")
    command.append(request.url)
    return command


def mpv_command(executable: str, request: PlayRequest) -> list[str]:
    command = [executable, "--force-window=yes", "--keep-open=no",
               f"--network-timeout={NETWORK_WAIT_SECONDS}"]
    headers = request.header_dict
    user_agent = headers.get("User-Agent", "eiga-player/0.1")
    command.append(f"--user-agent={user_agent}")
    referer = request.referer or headers.get("Referer", "")
    if referer:
        command.append(f"--referrer={referer}")
    fields = [f"{key}: {value}" for key, value in headers.items()
              if key.lower() not in {"user-agent", "referer"}]
    if fields:
        command.append("--http-header-fields=" + ",".join(fields))
    if request.is_youtube:
        command.append("--ytdl=yes")
    command.append(request.url)
    return command


def generic_command(spec: players.PlayerSpec, executable: str,
                    request: PlayRequest) -> list[str]:
    """Build a command for a registry entry without a dedicated builder.

    It passes only the metadata the player declared it can send, so a generic
    player is never handed flags it would reject.
    """
    command = [executable, *spec.args]
    headers = request.header_dict
    user_agent = headers.get("User-Agent")
    if user_agent and spec.user_agent_flag:
        command.append(spec.user_agent_flag.format(value=user_agent))
    referer = request.referer or headers.get("Referer", "")
    if referer and spec.referer_flag:
        command.append(spec.referer_flag.format(value=referer))
    extra = [f"{key}: {value}" for key, value in headers.items()
             if key.lower() not in {"user-agent", "referer"}]
    if extra and spec.headers_flag:
        command.append(spec.headers_flag.format(
            value=spec.header_separator.join(extra)))
    command.append(request.url)
    return command


# Players whose flags need more than the generic template.
BUILDERS = {"vlc": vlc_command, "mpv": mpv_command}


def build_command(spec: players.PlayerSpec, executable: str,
                  request: PlayRequest) -> list[str]:
    builder = BUILDERS.get(spec.key)
    if builder is not None:
        return builder(executable, request)
    return generic_command(spec, executable, request)


def _ytdlp_shim() -> tuple[tempfile.TemporaryDirectory[str], dict[str, str]]:
    """Expose the bundled yt_dlp Python package as an executable for mpv."""
    import yt_dlp  # noqa: F401  (import failure is the useful error here)

    directory = tempfile.TemporaryDirectory(prefix="eiga-player-ytdl-")
    # In a one-file build sys.executable is eiga-player itself, so the shim calls
    # its internal yt-dlp entry point instead of `python -m yt_dlp`.
    command = f'"{sys.executable}"{" " + YTDLP_FLAG if getattr(sys, "frozen", False) else " -m yt_dlp"}'
    if os.name == "nt":
        script = Path(directory.name) / "yt-dlp.cmd"
        script.write_text(f"@echo off\r\n{command} %*\r\n", encoding="utf-8")
    else:
        script = Path(directory.name) / "yt-dlp"
        script.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
        script.chmod(0o755)
    environment = dict(os.environ)
    environment["PATH"] = directory.name + os.pathsep + environment.get("PATH", "")
    return directory, environment


def _failed(returncode: int, output: str, elapsed: float,
            min_seconds: float = 2.0, patterns: bool = True) -> bool:
    if returncode != 0:
        return True
    if not patterns:
        # Generic players detach immediately and print nothing useful, so their
        # exit code is the only signal worth trusting.
        return False
    lowered = output.lower()
    if any(pattern in lowered for pattern in FATAL_OUTPUT_PATTERNS):
        return True
    if elapsed < min_seconds and any(pattern in lowered for pattern in FAILURE_PATTERNS):
        return True
    return elapsed < 0.5 and "error" in lowered


def _run(command: list[str], *, environment: dict[str, str] | None = None,
         min_seconds: float = 2.0, patterns: bool = True) -> RunOutcome:
    started = time.monotonic()
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   errors="replace", env=environment, check=False)
    except OSError as exc:
        return RunOutcome(success=False, reason=str(exc))
    elapsed = time.monotonic() - started
    output = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
    failed = _failed(completed.returncode, output, elapsed, min_seconds, patterns)
    return RunOutcome(success=not failed, returncode=completed.returncode,
                      output=output.strip(), elapsed=elapsed,
                      reason="" if not failed else (output.strip().splitlines() or ["playback failed"])[0])


def run_player(spec: players.PlayerSpec, request: PlayRequest) -> RunOutcome:
    """Run one registry player, adding the yt-dlp shim where it is supported."""
    executable = find_player(spec)
    if executable is None:
        return RunOutcome(success=False, reason=f"{spec.key} is not installed")
    shim: tempfile.TemporaryDirectory[str] | None = None
    environment: dict[str, str] | None = None
    if spec.ytdl and request.is_youtube:
        try:
            shim, environment = _ytdlp_shim()
        except (ImportError, OSError) as exc:
            print(f"[eiga-player] yt-dlp unavailable for {spec.name}: {exc}",
                  file=sys.stderr)
    try:
        # mpv and VLC print recognisable failure text; the rest do not, so only
        # their exit code is read. Assuming otherwise would make a closed player
        # look like a failure and reopen playback.
        outcome = _run(build_command(spec, executable, request),
                       environment=environment,
                       patterns=spec.key in BUILDERS)
    finally:
        if shim is not None:
            shim.cleanup()
    if outcome.success:
        print(f"[eiga-player] {spec.name} finished playback.")
    else:
        print(f"[eiga-player] {spec.name} failed: {outcome.reason}", file=sys.stderr)
    return outcome


def run_vlc(request: PlayRequest) -> RunOutcome:
    return run_player(players.get("vlc"), request)


def run_mpv(request: PlayRequest) -> RunOutcome:
    return run_player(players.get("mpv"), request)


def open_torrent(url: str) -> bool:
    """Last-resort OS torrent handoff when local torrent streaming fails."""
    try:
        opened = webbrowser.open(url)
    except (OSError, webbrowser.Error):
        opened = False
    if opened:
        print("[eiga-player] Opened the magnet in your default torrent app.")
        return True
    print("[eiga-player] No torrent handler opened. Copy this magnet link:",
          file=sys.stderr)
    print(url)
    return False
