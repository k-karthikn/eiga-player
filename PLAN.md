# eiga-player — implementation plan

Status: IMPLEMENTED (revised again: the webview player was removed).
Target directory: `/home/karthi/Projects/eiga-player`.

Confirmed decisions, in the order they were made:

1. **The system browser is the embed-page player.** It already has the codecs,
   DRM, ad and popup blocking, extensions, media keys and site-specific quirks a
   bundled window would have to imitate, and it tracks upstream for free. The
   in-house webview was deleted rather than kept unreachable.
2. **YouTube always uses mpv**, whatever the saved default says, unless a player is
   forced explicitly for that run.
3. **The player menu appears only when nothing else has decided**: no `--player`,
   no saved default, and more than one installed target can play the URL.
4. **Remembering is opt-in.** The answer to the menu is never saved
   automatically; `--default-player NAME` saves and `--default-player none`
   removes, so a default that later stops working is one command away.
5. **A saved default is a preference, not a guarantee.** It is used only when it is
   a valid candidate for the URL; otherwise eiga-player warns once and applies the
   normal rules.
6. **Detect more than VLC and mpv.** A registry plus per-player capability flags
   replaces the two hard-coded special cases, so any detected player that can carry
   the request's headers can be offered.

## Goal

A standalone cross-platform (Linux + Windows) binary that takes a **URL** and
handles playback itself:

1. YouTube (and other yt-dlp sites) → **mpv** directly.
2. Embed/watch pages → the **system browser**.
3. Direct media/HLS → an installed player, or the **loopback browser player**.
4. Magnets and `.torrent` URLs → bundled **libtorrent** stream, then rule 3.

The tool does not browse catalogues, scrape sites, or choose releases. You supply
the URL; it is a self-contained playback tool with a simple input contract.

## Input contract

```text
eiga-player <URL> [--title "Name"] [--referer URL]
             [--header "Name: value"]... [--cookies "cookie header"]
             [--kind media|stream|magnet]
             [--player auto|browser|NAME] [--vlc] [--mpv]
             [--default-player NAME|none] [--show-config] [--ask|--no-ask]
             [--timeout SECONDS] [--verbose] [--no-detach]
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
  "kind": "media",
  "player": "auto"
}
```

CLI flags override JSON fields. Exit codes: `0` success, `1` all backends failed /
no browser, `2` bad input or an impossible player choice, `130` interrupted.

## Resolution (`choose.py`) — the one place the four sources meet

| Priority | Source |
| --- | --- |
| 1 | `--player` / `--vlc` / `--mpv`, or JSON `"player"` (this run only) |
| 2 | saved `default_player` from `config.py`, when it is a candidate |
| 3 | the terminal menu, when interactive and more than one candidate exists |
| 4 | built-in priority: VLC, mpv, other registry players, browser |

`resolve()` is called by the CLI *before* `detach.spawn()`, so `route()`/`play()`
stay interaction-free library API. Asking is skipped when: `--json` is used,
`--no-ask`, `EIGA_NO_PROMPT=1`, no terminal, or a single candidate. `--ask` shows
the menu even when a default is saved. The menu prints to stdout and reads the
answer from `/dev/tty` (`CONIN$` on Windows) because `--json -` owns stdin.

## URL / target classification

| Input | Candidates |
| --- | --- |
| `magnet:` / HTTP(S) `.torrent` | bundled libtorrent → tokenized loopback HTTP stream → the normal media rules; OS torrent handler only if streaming or playback fails |
| YouTube host | mpv (mpv `--ytdl` + the bundled yt-dlp shim); browser if mpv is missing |
| `kind=stream`, HTML/embed page, `#watch`, `embed.` host | browser |
| Direct media (`.mp4/.mkv/.webm/...`, HLS `.m3u8`, probed `video/*`) | every installed player that can send the request's metadata, then browser |

Capability is data, not special cases: `players.py` records which metadata each
player can send (`cookies`, `referer`, `user-agent`, generic `headers`), so VLC is
excluded from cookie/header requests and mpv is not special-cased anywhere.

A **preflight check** (`httpx`, 5 s, ranged GET with the supplied headers) is no
longer used to choose a player; it only skips a page candidate that is already
dead before it reaches the browser. Preflight failures are logged, not fatal.

## Backends

### `players.py` — registry

`PlayerSpec` per player: key, display name, executable names, static args, header
flags (referer / user-agent / generic headers + separator), cookie support, env
override, yt-dlp support, priority. Entries: VLC, mpv, MPlayer, FFplay, GStreamer
`gst-play`, SMPlayer, Celluloid, Haruna, Totem, Parole, Dragon Player, PotPlayer,
MPC-HC, Windows Media Player, IINA. Detection is "is this program installed", never
"execute unknown binaries found on `PATH`".

### `backends.py`

- `find_executable(name, override_env, extra_paths)` — `PATH` lookup plus Windows
  Program Files / `%LOCALAPPDATA%` and Linux standard locations; explicit overrides
  `EIGA_VLC`, `EIGA_MPV`, `EIGA_<PLAYER>`.
- `find_player(spec)` / `available(request)` — installed **and** capable players, in
  priority order.
- `build_command(spec, executable, request)` — `vlc_command` / `mpv_command` keep
  their dedicated flags (`--play-and-exit`, `--force-window=yes`, `--ytdl`,
  `--http-header-fields`, …); everything else uses `generic_command`.
- **Failure rules:** for mpv/VLC, non-zero exit, exit in `< 2 s` with error output,
  or fatal patterns (`403`, `Failed to open`, `no suitable decoder`, …). For generic
  players only the exit code counts: their output is not standardised and they often
  detach immediately, so guessing would reopen playback the user just closed.
- The yt-dlp shim writes a tiny `yt-dlp`/`yt-dlp.cmd` into a temp dir that runs
  `sys.executable -m yt_dlp` (or `--_yt-dlp` when frozen) and prepends it to `PATH`
  for mpv only.

### `browser.py` — embed pages and the media player, without a bundled browser

- For HTML/embed URLs: `webbrowser.open(url)`; if that fails, print the URL for
  manual copying and fail.
- For direct media/HLS when the browser is chosen: start a loopback HTTP server
  (stdlib `ThreadingHTTPServer`, `127.0.0.1`, ephemeral port, random token):
  - `/player` — minimal HTML page with `<video controls>`; native playback for
    MP4/WebM, bundled `hls.min.js` for `.m3u8`.
  - `/media?u=...&t=<hmac>` — proxy the original URL with stored headers, referer
    and cookies; forward `Range`, content type/length and redirects; stream chunks
    via `httpx`. Tokens are HMAC-signed with a per-run secret.
  - `/ping?t=<token>` — the page pings every 2 s; the server shuts down after 15 s
    of silence, which is how a closed tab ends playback.
  - HLS playlists are rewritten into signed `/media?t=` URLs for segments and keys.
- No Chromium/Gecko/WebKit is downloaded or embedded.

### `config.py` — saved preference

`~/.config/eiga-player/config.toml` (Linux, honours `XDG_CONFIG_HOME`) or
`%APPDATA%\eiga-player\config.toml` (Windows), overridable with `EIGA_CONFIG`:

```toml
default_player = "mpv"
```

Hand-written TOML subset (no `tomllib`, so 3.10 works), atomic write via
temp-file + rename, unknown keys preserved, read-only home reported as an error
instead of swallowed, unreadable file treated as "no preferences".

## Why not bundle players or a browser engine

Bundling VLC/mpv means shipping plugin trees and native libs per OS/architecture,
plus codec/licensing weight; bundling a browser engine is far worse and would need
permanent maintenance to keep DRM, codecs and site quirks working. v1 ships a
**one-file orchestrator binary** (PyInstaller) and discovers the engines on the
host. Removing the webview also removed pywebview, PyGObject and the whole
GTK/WebKitGTK runtime requirement, which shrank the binary and the spec.

## Project layout

```text
/home/karthi/Projects/eiga-player/
  PLAN.md
  README.md
  AGENT.md
  pyproject.toml
  eiga-player.spec
  build.sh / build.ps1
  .github/workflows/   # ci.yml, verify.yml, build-binaries.yml, release.yml
  src/eiga_player/
    __init__.py
    __main__.py
    cli.py             # argparse, JSON input, resolve-then-detach, exit codes
    players.py         # registry + capability rules
    config.py          # saved default player (TOML subset, atomic write)
    choose.py          # precedence + candidate list + /dev/tty menu
    detach.py          # detached background child (own session + log)
    models.py          # PlayRequest dataclass, validation
    router.py          # the non-interactive playback chain
    backends.py        # discovery, command building, players, OS torrent fallback
    torrent/           # local torrent package: config, errors, selection,
                       # session, reader, server, stream (+ __init__ facade)
    preflight.py       # httpx reachability check
    browser.py         # webbrowser handoff + loopback proxy + heartbeat
    browser_page.py    # player HTML + HLS playlist rewrite
    assets/hls.min.js  # vendored once, served by the proxy
  tests/
    test_cli.py, test_choose.py, test_config.py, test_players.py,
    test_detach.py, test_router.py, test_backends.py, test_browser.py, ...
```

## Tests (offline, `unittest` + `httpx.MockTransport` + mocked `subprocess`)

- Input parsing: URL/flags, JSON from stdin/file, bad input → exit 2.
- Precedence: explicit player, saved default, menu, fallback order; `--ask` /
  `--no-ask` / `EIGA_NO_PROMPT`; a saved default that is not a candidate.
- Capability: VLC excluded from cookie/header requests; error text names the gap.
- Menu: numbers, names, empty answer (default), quit, junk, end of input.
- Config: round-trip, removal, comments, unknown keys, atomic-write cleanup.
- Routing: YouTube → mpv (browser without mpv); embed page → browser; dead page
  candidate skipped, final one opened; media → first capable player; a closed
  player is success and is not reopened; missing player at run time → browser.
- Proxy: headers/referer/cookies forwarded, `Range` forwarded, HLS rewrite, token
  rejection, no external bind, cleanup, ping/heartbeat.
- Cross-platform paths: Windows and Linux executable discovery with patched `PATH`.

## Build / release

- Linux: `./build.sh` (locked `uv sync`, CI checks, then
  `uv run pyinstaller --clean --noconfirm eiga-player.spec`).
- Windows: `./build.ps1` with the same checks → `eiga-player.exe`.
- GitHub Actions matrix: `linux-x86_64`, `windows-x86_64`.
- Verify: `python -m unittest discover -s tests -v`, `python -m compileall -q src`,
  `python -m ruff check src tests scripts`, `scripts/check_bundle_modules.py`,
  `scripts/check_docs.py`, `scripts/check_vendored_sync.py`, and an sdist clean-install
  check via `scripts/check_sdist.py`. Tests stay offline with mocked backends.

## Build result

Implemented as described, then revised twice. The last-resort player was first a
pywebview window; it is now the system browser plus a loopback proxy player, and the
webview module, `pywebview` and `PyGObject` are gone. The displaced responsibilities
were picked up deliberately: dead page candidates are skipped before the browser
opens, and the browser player reports liveness through a 2 s heartbeat so a closed
tab ends playback. The frozen binary keeps an internal `--_yt-dlp` entry point so
the bundled yt-dlp works from the shim created for mpv.

The tool is standalone; no companion program is needed to use it.
