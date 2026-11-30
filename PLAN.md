# eiga-player — implementation plan

Status: CONFIRMED AND IMPLEMENTED (revised). Target directory: `/home/karthi/Projects/eiga-player`.

Confirmed decisions: a **native webview player window** (pywebview: WebView2 on
Windows, WebKitGTK on Linux) with no browser chrome, not a browser tab; discover
installed VLC/mpv with env overrides; keep the system browser only as an emergency
fallback if the webview backend cannot start; normal OS-styled window; entirely
standalone — no companion program is required.

## Goal

A standalone cross-platform (Linux + Windows) binary that takes a **URL** and handles
all playback itself, replacing the need for separate VLC/mpv/browser steps:

1. YouTube (and other yt-dlp sites) → **mpv** directly.
2. Any other URL → **VLC** first.
3. If VLC fails → **mpv**.
4. If both fail → **dedicated player window** backed by the OS webview (WebView2 on
   Windows, WebKitGTK on Linux), with no browser chrome and no bundled browser.
   Embed/watch pages load directly in that window; direct media/HLS URLs use a tiny
   loopback proxy serving a minimal HTML player page so header/referer/cookie
   requirements are still satisfied. The system browser is emergency-only, when the
   webview backend cannot start.

The player does not browse catalogues, scrape sites, or choose releases. You supply
the URL; it is a self-contained playback tool with a simple input contract.

## Input contract

Primary form:

```text
eiga-player <URL> [--title "Name"] [--referer URL]
             [--header "Name: value"]... [--cookies "cookie header"]
             [--kind media|stream|magnet]
             [--timeout SECONDS] [--verbose]
```

Machine-friendly form (for scripts and other callers):

```text
eiga-player --json -      # reads one JSON object from stdin
eiga-player --json file.json
```

```json
{
  "url": "https://...",
  "title": "Movie",
  "referer": "https://site/page",
  "headers": {"User-Agent": "...", "Referer": "..."},
  "cookies": "key=value; ...",
  "kind": "media"
}
```

CLI flags override JSON fields when both are supplied. Exit codes: `0` success,
`1` all backends failed / no browser, `2` bad input, `130` interrupted.

## URL classification (`router.py`)

| Input | Route |
| --- | --- |
| `magnet:` / HTTP(S) `.torrent` | bundled libtorrent → tokenized loopback HTTP stream → VLC → mpv → player window; OS torrent handler only if streaming fails |
| YouTube / yt-dlp host (`youtube.com`, `youtu.be`, `m.youtube.com`, `music.youtube.com`, configurable list) | mpv directly (mpv `--ytdl` + yt-dlp) |
| `kind=stream`, HTML/embed page, URL with `#watch` | browser fallback: open the page itself |
| Direct media (`.mp4/.mkv/.webm/...`, HLS `.m3u8`, or probed `video/*`/`application/octet-stream`) | VLC → mpv → browser proxy player; cookies/custom headers skip VLC |

The torrent HTTP adapter translates `Range` offsets into libtorrent piece deadlines,
so VLC/mpv seeking pulls the requested piece on demand instead of waiting for a full
sequential download to reach it. Bytes are served only after the piece verifies.

A **preflight check** (`httpx`, 5 s timeout, ranged GET or HEAD with the supplied
headers/referer/cookies) avoids launching a doomed player. Preflight failures are
logged, not fatal: the chain still tries mpv and the browser.

## Backends

### `backends.py`

- `find_executable(name, override_env, extra_paths)` — `PATH` lookup plus Windows
  Program Files / `%LOCALAPPDATA%` and Linux standard locations; explicit overrides
  `EIGA_VLC`, `EIGA_MPV`, `EIGA_YTDLP`.
- `run_vlc(url, ctx)` — `--play-and-exit`, `--no-one-instance`, referer and
  user-agent options; capture stderr. VLC has no cookie/custom-header option, so
  those requests go to mpv or the proxy instead.
- `run_mpv(url, ctx)` — mpv with `--force-window=yes`, `--ytdl` for YouTube,
  `--referer`, `--user-agent`, `--http-header-fields`/`--header` for custom headers,
  `--script-opts=ytdl_hook-ytdl_path=...` where applicable.
- **Failure rules:** executable missing, non-zero exit, exit in `< 2 s` with error
  output, or fatal patterns (`403`, `access error`, `Failed to open`, `connection
  failed`, `no suitable decoder`) in output. VLC's RC/HTTP status polling is deferred;
  exit code + early-exit + stderr is enough for v1 and is fully testable.
- yt-dlp may be bundled as a Python dependency: at runtime write a tiny `yt-dlp`
  shim (`yt-dlp.cmd` on Windows, shell script on Linux) into a temp dir that executes
  `sys.executable -m yt_dlp`, and prepend that dir to `PATH` for mpv. This keeps
  YouTube working in a one-file binary without shipping a second binary.

### `browser.py` — "support like browser" without bundling a browser

- For HTML/embed URLs: `webbrowser.open(url)`; if it returns false, print the URL for
  manual copy and fail.
- For direct media/HLS URLs: start a loopback HTTP server (stdlib
  `ThreadingHTTPServer`, `127.0.0.1`, ephemeral port, random token in every URL):
  - `/player` — minimal HTML page with `<video controls>`; native playback for
    MP4/WebM, bundled `hls.min.js` for `.m3u8` (a ~300 KB JS asset, not a browser).
  - `/media?t=<hmac>` — proxy the original URL with all stored headers, referer and
    cookies; forward `Range`, content type/length and redirects; stream chunks via
    `httpx`. Tokens are HMAC-signed with a per-run secret so only URLs minted by the
    playlist rewriter are fetchable.
  - HLS playlists are rewritten: relative segment/key URLs become absolute and are
    re-minted as signed `/media?t=` URLs, so hls.js can fetch them through the proxy.
  - Serve until interrupted or `--timeout` (0 = forever); clean up on exit.
  - Open `http://127.0.0.1:<port>/player?t=...` in the OS default browser.
- No Chromium/Gecko/WebKit is downloaded or embedded. Works on Windows and Linux
  because Python's `webbrowser` and a loopback socket are portable.

## Why not bundle VLC/mpv themselves

Bundling the engines means shipping VLC's plugin tree and mpv's native libs for every
OS/architecture, with large size and licensing/terminux complications. v1 ships a
**one-file orchestrator binary** (PyInstaller) and discovers the
engines on the host, with env overrides. A later phase can add optional portable
engine bundles per platform; the router/backends stay unchanged.

## Project layout

```text
/home/karthi/Projects/eiga-player/
  PLAN.md
  README.md
  pyproject.toml
  eiga-player.spec
  build.sh / build.ps1
  .github/workflows/build.yml
  src/eiga_player/
    __init__.py
    __main__.py
    cli.py             # argparse, JSON input, exit codes
    detach.py          # detached background child (own session + log)
    models.py          # PlayRequest dataclass, validation
    router.py          # classification + fallback chain
    backends.py        # executable discovery, VLC/mpv runs, OS torrent fallback, shim
    torrent/           # local torrent package: config, errors, selection,
                       # session, reader, server, stream (+ __init__ facade)
    preflight.py       # httpx reachability check
    browser.py         # webbrowser + loopback proxy
    browser_page.py    # player HTML + HLS playlist rewrite
    assets/hls.min.js  # vendored once, served by the proxy
  tests/
    test_cli.py, test_detach.py, test_router.py, test_backends.py, test_browser.py
```

## Tests (offline, `unittest` + `httpx.MockTransport` + mocked `subprocess`)

- Input parsing: URL/flags, JSON from stdin/file, bad input → exit 2.
- Routing: YouTube → mpv only; normal → VLC then mpv; stream page → browser;
  magnet/`.torrent` → local libtorrent stream → VLC/mpv/window, with the OS handler
  only as a failure fallback; kind=stream preserved.
- Failure chain: missing VLC, non-zero exit, early-exit-with-errors → mpv; both
  fail → browser; browser fails → clear manual-copy message + exit 1.
- Proxy: headers/referer/cookies forwarded, `Range` forwarded, HLS playlist and
  segment rewriting, token rejection, no external bind, cleanup.
- Cross-platform paths: Windows and Linux executable discovery with patched `PATH`.

## Callers

Any script, downloader, or program can call the binary with a URL and optional
metadata via the CLI or JSON input. The tool has no dependency on another application.

## Build / release

- Linux: `./build.sh` (locked `uv sync`, CI checks, then
  `uv run pyinstaller --clean --noconfirm eiga-player.spec`).
- Windows: `./build.ps1` with the same checks → `eiga-player.exe`.
- GitHub Actions matrix: `linux-x86_64`, `windows-x86_64` (plus aarch64/Termux if
  needed later). Assets uploaded per target.
- Verify: `python -m unittest discover -s tests -v`, `python -m compileall -q src`,
  `python -m ruff check src tests scripts`, `scripts/check_bundle_modules.py`,
  `scripts/check_docs.py`, `scripts/check_vendored_sync.py`, and an sdist clean-install
  check via `scripts/check_sdist.py`. Tests stay offline with mocked backends.

## Build result

Implemented as described, then revised after user feedback: the last-resort player
is now a pywebview window instead of a browser tab. The offline test suite passes,
`compileall` and ruff are clean, and a one-file Linux binary was built with
PyInstaller. Real
webview smoke tests under a temporary X server confirmed both the VLC → mpv →
webview-window media chain (no browser opened) and the embed-page path. Embed/watch
URLs (e.g. `/embed/...`) are now classified automatically and loaded directly in the
player window instead of being fed to `<video>` through the proxy; that misclassification
caused the reported broken-pipe errors. Client disconnects are now silent. The frozen
binary also exposes an internal `--_yt-dlp` entry point so the bundled yt-dlp works
from the yt-dlp shim created for mpv.

The tool is standalone; no companion program is needed to use it.
