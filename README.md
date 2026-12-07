# eiga-player

eiga-player is a **standalone tool built to handle different links and URLs in one
place**. It removes the need for separate tools like VLC, mpv and a browser: give it
a URL (or a JSON request) and it picks the right way to play it. It works on both
**Windows and Linux**.

You supply the URL — the tool does not scrape sites, search catalogues, or choose
releases. It handles direct media files, HLS playlists, YouTube links, embed/watch
pages, magnet links and `.torrent` URLs, including the headers, referer and cookies
those URLs often need.

## What it handles

1. **YouTube links** → mpv only (default), with yt-dlp support built in.
2. **Direct media / HLS URLs** (default) → VLC only when VLC is installed.
   If VLC is missing/unavailable, eiga-player falls back to mpv. If VLC is
   installed, its close/exit is treated as the end of that attempt (no mpv/webview
   fallback), so intentionally closing VLC does not reopen playback.
   Requests with cookies or arbitrary headers use mpv by default, because VLC
   cannot send them.
3. **Embed / watch pages (webstreams)** → opened directly in a dedicated player
   window. They are detected automatically from `/embed/`, `/watch`, `#watch`,
   `.html`, etc.; use `--kind stream` if a site's URL needs help.
4. **Magnet links and `.torrent` URLs** → streamed locally through the bundled
   libtorrent engine, then played as a normal local media URL using the same
   player rules. Your OS torrent handler is used only if local streaming fails.
5. **Manual player choice:** pass `--vlc` or `--mpv` to force a specific player.
   When a player is forced, only that player is used for that request.
6. **Fallback (when no selected media player is available / webstream path):** a
   dedicated player window is used:
   - a normal OS window (title bar, no URL bar, tabs, or browser toolbar) backed by
     the system webview — WebView2 on Windows, WebKitGTK on Linux;
   - direct media/HLS is served through a small loopback proxy with a minimal
     `<video>` page (bundled `hls.js`), so referer/headers/cookies still reach the
     source.
   If that window cannot start, the URL is opened in your system browser. On Linux,
   missing PyGObject/WebKitGTK is detected before pywebview is asked to create a
   window, so no GTK/Qt import tracebacks are printed. If no browser opens either,
   the URL is printed for manual copying. Stream pages that report
   `MEDIA_NOT_FOUND` / "Media not found" are treated as failures, so the player can
   try the next candidate instead of leaving you on a dead embed.
7. **Candidate list:** repeat `--fallback URL` (or pass `fallbacks` / `candidates`
   in JSON) to try alternate URLs in order. All candidates inherit the request's
   title, referer, headers, cookies and player choice. A detectable/eligible failure
   advances to the next candidate; the system-browser handoff is reserved for the
   final one. Magnets, `.torrent` URLs and YouTube links always use their
   single-URL behavior.

No browser or media player is bundled — the tool uses what your system already has.
A BSD-licensed `libtorrent` engine is bundled for torrent playback.

## Quick start

```bash
# Direct media URL
eiga-player "https://example.com/movie.mp4" \
  --title "Leo" \
  --referer "https://example.com/" \
  --header "User-Agent: Mozilla/5.0"

# Embed page — quote URLs containing '&'
eiga-player "https://embed.vidsrc.si/embed/tv/95479/1/1?autoplay=1&ds_lang=en"

# Dead embed with a backup, in priority order
eiga-player "https://example.com/embed/first" --kind stream \
  --fallback "https://example.com/embed/second"

# YouTube
eiga-player "https://www.youtube.com/watch?v=xxxx"

# Magnet or .torrent URL
eiga-player "magnet:?xt=urn:btih:..."
eiga-player "https://example.com/movie.torrent"
```

Unquoted `&` makes the shell treat the rest as a background command, so the player
receives a truncated URL. Always quote URLs with query parameters.

From source, in the project directory:

```bash
uv run python -m eiga_player "URL"
# or, after `uv sync`, the installed command
uv run eiga-player "URL"
```

## Use as a Python library

The same package is importable without argparse and without terminating your process:

```python
from eiga_player import PlayRequest, play

request = PlayRequest(
    "https://example.com/movie.mp4",
    title="Leo",
    referer="https://example.com/",
    headers={"User-Agent": "Mozilla/5.0"},
)
played = play(request)  # True on success, False if every backend failed
```

`route` is also exported as an alias of `play`. Argument parsing, exit codes and
the bundled yt-dlp shim stay in the CLI layer; the library entry point only returns
a bool.

## JSON input

For scripts or other programs, pass a JSON file or stdin:

```bash
eiga-player --json - <<'EOF'
{
  "url": "https://example.com/embed/123",
  "title": "Episode 1",
  "referer": "https://example.com/",
  "headers": {"User-Agent": "Mozilla/5.0"},
  "cookies": "session=abc",
  "kind": "stream",
  "timeout": 0,
  "fallbacks": ["https://example.com/embed/backup"]
}
EOF
```

```bash
eiga-player --json request.json
```

CLI flags override JSON fields.

| Field | Meaning |
| --- | --- |
| `url` | URL to play (required; HTTP(S) or `magnet:`) |
| `title` | Window title |
| `referer` | Source page URL; many hosts require this to allow playback |
| `headers` | Object of HTTP header strings |
| `cookies` | Cookie header |
| `kind` | `media` (media file/playlist), `stream` (embed/watch page), or `magnet` |
| `player` | `auto` (default), `vlc`, or `mpv` |
| `fallbacks` / `candidates` | Ordered alternate URLs tried when the previous candidate fails |
| `timeout` | Seconds before the player window auto-closes; `0` = until you close it |
| `verbose` | Show local proxy request logs |

Exit codes: `0` playback started (or played in the foreground), `1` background
start failed or every option failed, `2` bad input, `130` interrupted.

`--timeout` is handy for automation and testing; normal interactive use should leave
it at `0` and close the window yourself.

## Flags

```
usage: eiga-player [-h] [--json PATH] [--title TITLE] [--referer REFERER]
                   [--header NAME: VALUE] [--cookies COOKIES]
                   [--fallback URL] [--kind {media,stream,magnet}]
                   [--vlc] [--mpv] [--timeout SECONDS] [--verbose]
                   [--detach] [--no-detach] [--version]
                   [url]
```

By default the CLI returns as soon as playback starts: a detached child owns the
player and the local stream in its own session, so closing the terminal does not
kill the window. The child's output goes to a temporary log whose path is printed
at launch. Use `--no-detach` to keep the old behavior and wait in the terminal
until the player closes. `--header` and `--fallback` can be repeated. Run
`eiga-player --help` for the full list. A single URL without fallbacks behaves
exactly as before.

## Torrent playback

Magnets and HTTP(S) `.torrent` URLs are handled in-process by `libtorrent`. It finds
peers via DHT/LSD/trackers and downloads the selected video file. The engine is driven
with libtorrent's native piece deadlines: the container header and, for MP4 files,
the possible `moov` tail are requested before playback starts and their deadlines are
refreshed while waiting. After that, every byte range the player asks for is translated
into a refreshed deadline for the corresponding torrent piece, so libtorrent fetches
what the player actually needs.

The bytes are exposed as a tokenized URL on `127.0.0.1` using an ephemeral port, with
HTTP `Range` support. **Seeking works** in VLC, mpv and the player window: a seek makes
a new range request, eiga-player requests that piece on demand, and only verified bytes
are served. A jump into a part of the file nobody in the swarm has cached waits for the
piece instead of returning an HTTP 503 — players treat 503 as a fatal media error and
close the window. VLC reconnects on a dropped connection and mpv is given a long
network timeout while the swarm catches up.

Downloads use a temporary directory and are removed when playback ends. The stream
is not seeded afterwards. If metadata cannot be resolved or no data pieces arrive in
time, eiga-player prints peer/rate diagnostics and falls back to your OS torrent
handler. The default wait for the first playable pieces is 180 seconds; slow swarms
can be given more time:

```bash
EIGA_TORRENT_INITIAL_WAIT=300 eiga-player "magnet:?xt=urn:btih:..."
```

## System requirements and overrides

VLC and mpv are found on `PATH` and in common install locations. You can force specific
binaries with environment variables:

```bash
EIGA_VLC=/path/to/vlc      # force a VLC executable
EIGA_MPV=/path/to/mpv      # force an mpv executable
EIGA_NO_WEBVIEW=1          # skip the player window, test the emergency browser path
```

The player window needs WebView2 on Windows (present on most Windows 10/11 installs)
or WebKitGTK on Linux (`libwebkit2gtk-4.1`, `gir1.2-webkit2-4.1`). VLC cannot receive a
`Cookie` header or arbitrary headers from the command line, so eiga-player skips VLC
when `--cookies` or `--header` extras are supplied; mpv and the window proxy can send
them.

## Install and build

Python 3.10–3.13 is required to build from source; `libtorrent` wheels are not yet
published for Python 3.14.

```bash
uv sync
uv run python -m unittest discover -s tests -v
uv run python -m compileall -q src
uv run ruff check src tests scripts
uv run python scripts/check_bundle_modules.py
uv run python scripts/check_docs.py
uv run python scripts/check_vendored_sync.py
uv run python -m eiga_player --help
```

Build a single-file binary:

```bash
./build.sh                      # Linux/Termux → dist/eiga-player
./build.sh --install            # also copy to ~/.local/bin
./build.sh --version 1.2.3      # build a specific release version
```

On Windows:

```powershell
.\build.ps1                    # dist\eiga-player.exe
.\build.ps1 -Install           # also copy to %LOCALAPPDATA%\Programs\eiga-player
.\build.ps1 -Version 1.2.3     # build a specific release version
```

CI builds Linux x86_64 and Windows x86_64 binaries from the same spec. The binary
includes Python, yt-dlp, httpx, pywebview, hls.js and libtorrent; it does **not**
bundle VLC, mpv, WebView2/WebKitGTK or a browser. The same source also builds a wheel
and sdist with `uv build`; `python scripts/check_sdist.py` installs the sdist in a
clean virtual environment and verifies the bundled `hls.js` asset. Installing the
package provides both `import eiga_player` and the `eiga-player` command.

## Releases and version bumps

**Every push to `main` publishes a release automatically.** CI reads the latest GitHub
release tag, bumps the patch number (`v0.1.0` → `v0.1.1`), commits the new version to a
release commit, pushes a tag pointing at that commit, and lets the tag run build and
publish. The tagged source, binary, wheel and sdist therefore report the same version.
No manual tag or file edit is needed; PyPI uploads skip an already-published version,
and the workflow can also be run manually from the Actions tab.

To force an exact version instead, push a semantic tag:

```bash
git tag v0.2.0
git push origin v0.2.0
```

A release then contains `eiga-player-0.2.0-linux-x86_64` and
`eiga-player-0.2.0-windows-x86_64.exe`, and the binary reports `eiga-player 0.2.0`.

## Security notes

The loopback proxy binds only to `127.0.0.1` on an ephemeral port. Every proxied URL is
HMAC-signed with a per-run secret, so another local program cannot use the page to make
the player fetch arbitrary URLs. The torrent stream uses the same loopback-only model
with a random per-run path token. Header values are checked for CR/LF injection. The
bundled `hls.js` is a JavaScript file, not a browser.

`eiga-player` is distributed under the BSD 3-Clause license; see `LICENSE`.
The bundled `libtorrent` engine is also BSD 3-Clause licensed.

## Disclaimer

This project does not host media. Use it only with content you are allowed to access,
and follow the terms of the source sites.
