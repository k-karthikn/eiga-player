# AGENT.md — eiga-player

Standalone Windows/Linux URL player. One URL in → an installed player (VLC, mpv,
or another detected player), your browser, or the loopback browser player. No
scraping, no bundled browser/media player, no companion app; the bundled libtorrent
engine streams magnets and `.torrent` URLs locally.

## Layout
- `src/eiga_player/main.py` (PyInstaller entry), `src/eiga_player/`: implementation
- `__init__.py` library API (`PlayRequest`, `play`/`route`, `__version__`); CLI parsing
  and exit codes stay in `cli.py`/`main.py`; `route()` only returns a bool
- `models.py` validation · `cli.py` flags/JSON · `players.py` registry ·
  `config.py` saved default · `choose.py` resolution + terminal menu ·
  `router.py` decision chain
- `detach.py` background child (new session, stdin payload, log) · `backends.py`
  detection, command building, players + OS torrent fallback + yt-dlp shim ·
  `preflight.py` HTTP probe
- `torrent/` local torrent package: `config.py` limits, `errors.py` exceptions,
  `selection.py` file choice, `session.py` libtorrent setup/alerts/metadata,
  `reader.py` verified piece reads, `server.py` signed loopback Range server,
  `stream.py` lifecycle and `open_stream()`
- `browser.py` signed loopback proxy + heartbeat · `browser_page.py` player HTML +
  HLS rewrite · `assets/hls.min.js`
- `tests/` unittest · `scripts/set_version.py` · `scripts/next_version.py` ·
  `scripts/check_bundle_modules.py` · `.github/workflows/release.yml`

## Behavior
Resolution order: `--player`/`--vlc`/`--mpv` (or JSON `player`) → saved
`default_player` → menu when nothing decided and more than one target can play →
built-in priority (VLC, mpv, other players, browser). YouTube always uses mpv,
ignoring the saved default, unless a player is forced explicitly; without mpv the
page opens in the browser. Embed/watch pages always go to the system browser, so
they never prompt. Direct media/HLS lists every installed player that can send the
request's metadata, then the browser. A saved default is used only when it is a
candidate; otherwise a one-line warning and normal rules. Cookies/custom headers
exclude players that cannot carry them (VLC can't). A normal player close is
success and never reopens playback; only a detectable failure advances to the next
candidate. Magnets and HTTP(S) `.torrent` URLs → bundled libtorrent → tokenized
loopback HTTP stream, then the same media rules; the OS torrent handler is only the
engine/playback failure fallback. The CLI detaches by default; `--no-detach` waits
in the terminal. Torrent Range requests wait for slow pieces instead of returning
503. `kind` is `media|stream|magnet`; `player` is `auto|browser|<registry key>`.

## Commands
```bash
uv sync
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m compileall -q src
.venv/bin/python -m ruff check src tests scripts
.venv/bin/python scripts/check_bundle_modules.py
.venv/bin/python scripts/check_docs.py
.venv/bin/python scripts/check_vendored_sync.py
uv run --with build python -m build   # wheel + sdist in dist/
.venv/bin/python scripts/check_sdist.py
uv run pyinstaller --clean --noconfirm eiga-player.spec
./build.sh [--version X.Y.Z] [--install]   # locked deps + CI checks + binary
```
Binary: `dist/eiga-player` / `dist/eiga-player.exe`. Overrides: `EIGA_VLC`,
`EIGA_MPV`, `EIGA_<PLAYER>` for any other registry entry, `EIGA_CONFIG`,
`EIGA_NO_PROMPT=1`.

## Rules
- Keep files small and modular: never dump a large all-in-one file or a long
  do-everything function. Split a module past roughly 300 lines, or whenever it
  mixes distinct responsibilities, into a package of focused modules with a thin
  `__init__.py` facade so callers and tests keep a stable import surface.
- Tests stay offline: mock subprocess/webbrowser/httpx; never launch real playback.
- Keep Windows + Linux compatibility; CI run steps use `bash`.
- Keep the one-file binary lean: the spec excludes GTK/WebKitGTK/Qt/ICU libraries,
  icon themes and locales. There is no embedded webview any more, so never re-add
  `pywebview`, `PyGObject`, `gi` typelibs or the WebKitGTK GNUTLS chain. Keep Python,
  stdlib extensions, site-packages and `hls.min.js`.
- Do not UPX-compress Windows builds: Wine fails to initialize the compressed
  `python313.dll` before the app starts. Linux binaries may stay UPX-compressed.
- Keep `libtorrent==2.0.14`: later 2.0.x releases dropped macOS 14 and some
  Python 3.10 wheels. Bundle its shared library and hidden imports in the spec.
- Header fidelity: `PlayRequest.header_dict` decodes `Referer`/`Cookie` case-insensitively
  and adds the dedicated fields only once. Player capability lives in `players.py`:
  each entry declares which metadata (cookies, referer, UA, generic headers) it can
  send, and `players.missing()` drives both the candidate list and the "cannot send
  X" error. VLC cannot carry cookies or arbitrary headers, so those requests exclude
  it (unless the user forces VLC, which then errors or re-asks). A media suffix
  overrides `/watch/`/`/embed/` page heuristics.
- Only mpv and VLC have dedicated command builders and readable failure output.
  Generic registry players are invoked as `executable [args] [flags] url` and judged
  by exit code alone; treating their stderr like VLC's would make a closed player look
  like a failure and reopen playback.
- The player menu never runs inside the router or the detached child: the CLI
  resolves a concrete target first, `route()`/`play()` stay interaction-free. The
  menu is printed to stdout and the answer read from `/dev/tty` (`CONIN$` on
  Windows) because `--json -` occupies stdin. `config.py` is a hand-written TOML
  subset (no `tomllib`) with an atomic write; keep it tolerant of a read-only home
  and of unknown keys.
- HLS detection in the player page must inspect the signed proxy URL's `u` parameter;
  testing the proxy URL string itself misses `.m3u8` because it is query-encoded.
- The browser player cannot report a closed tab, so `render_player_page` pings
  `/ping` every 2 seconds and `BrowserPlayer` shuts the proxy down after
  `IDLE_SECONDS` of silence. Keep them in sync; without the heartbeat the detached
  child and its loopback port live until `--timeout`.
- Version is in `pyproject.toml`, `src/eiga_player/__init__.py` and `uv.lock`;
  `scripts/set_version.py` updates all three and `scripts/next_version.py` resolves
  the next release (patch bump from the latest release, skipping existing or orphan
  tags). `scripts/check_docs.py`, `scripts/check_sdist.py` and
  `scripts/check_vendored_sync.py` guard docs, sdist and vendored-copy drift. Every
  push to `main` runs `release.yml`: `verify.yml` must pass, then the patch is
  bumped, a release commit/tag is pushed, and the same run builds both binaries,
  creates the GitHub release (with `SHA256SUMS`) and publishes to PyPI via OIDC
  trusted publishing (no stored token). A pushed `vX.Y.Z` tag or a manual
  `workflow_dispatch` releases that exact version; PyPI fails rather than skipping
  an already-published version. `MANIFEST.in` keeps `hls.min.js` in the sdist;
  `package-data` keeps it in the wheel. `build-binaries.yml` is the reusable
  Linux/Windows matrix build; `ci.yml` verifies pull requests via `verify.yml`.
- `webview_player.py`, `pywebview` and `PyGObject` were removed on purpose: the
  system browser already has the codecs, DRM and site quirks a bundled window would
  have to imitate. Do not reintroduce a webview; extend `browser.py` instead.
- The candidate list (`--fallback` / JSON `fallbacks`) is inherited metadata:
  candidates share the primary URL's title/referer/headers/cookies/player. Advance only
  on an eligible detectable failure; a normal player close is success. A page
  candidate that fails the preflight probe is skipped for the next one; the final
  candidate's page is opened anyway because a browser handoff cannot report an
  in-page failure. Never add provider-specific URLs here.
- Update README and tests with behavior changes. When vendored into `eiga-cli`,
  sync the changed module there too; `check_vendored_sync.py` reports drift and
  `--strict` turns it into a failure.
