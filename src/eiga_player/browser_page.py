"""Player page and HLS playlist helpers for the loopback browser proxy."""

from __future__ import annotations

import html
import json
import re
import sys
from importlib.resources import files
from pathlib import Path
from urllib.parse import urljoin


def hls_script() -> str:
    """Return the vendored hls.js asset (a script, not a bundled browser).

    ``importlib.resources`` covers normal wheels/editable installs; frozen
    one-file builds can read the same file from PyInstaller's extraction dir.
    """
    try:
        return (files(__package__ or "eiga_player")
                .joinpath("assets/hls.min.js").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        bundle = getattr(sys, "_MEIPASS", None)
        if bundle:
            try:
                return (Path(bundle) / "eiga_player" / "assets" / "hls.min.js").read_text(
                    encoding="utf-8")
            except OSError:
                pass
        return ""


def rewrite_hls(text: str, base_url: str, sign) -> str:
    """Rewrite playlist entries and key URIs as signed proxy URLs."""
    lines = []
    for line in text.splitlines():
        if line.startswith("#"):
            def replace_uri(match: re.Match[str]) -> str:
                target = urljoin(base_url, match.group(1))
                return f'URI="{sign(target)}"'
            lines.append(re.sub(r'URI="([^"]+)"', replace_uri, line))
        elif line.strip():
            lines.append(sign(urljoin(base_url, line.strip())))
    return "\n".join(lines) + "\n"


def render_player_page(title: str, media_url: str) -> str:
    """Build the minimal ``<video>`` page served by the loopback proxy."""
    safe_title = html.escape(title)
    source = json.dumps(media_url)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{safe_title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>html,body{{margin:0;background:#000;color:#fff}}video{{width:100vw;height:100vh;display:block}}</style>
</head><body><video id="player" controls autoplay playsinline></video>
<script src="/hls.min.js"></script>
<script>
const source = {source};
const video = document.getElementById('player');
if (/\\.m3u8(?:\\?|$)/i.test(source) && window.Hls && Hls.isSupported()) {{
  const hls = new Hls({{enableWorker: true}});
  hls.loadSource(source);
  hls.attachMedia(video);
}} else {{
  video.src = source;
}}
</script></body></html>
"""
