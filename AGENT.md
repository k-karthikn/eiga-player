# AGENT.md — eiga-player

Standalone Windows/Linux URL player. One URL in → VLC, mpv, or a native webview
player window. No scraping, no bundled browser/media player, no companion app;
the bundled libtorrent engine streams magnets and `.torrent` URLs locally.

## Layout
- `src/eiga_player/main.py` (PyInstaller entry), `src/eiga_player/`: implementation
- `__init__.py` library API (`PlayRequest`, `play`/`route`, `__version__`); CLI parsing
  and exit codes stay in `cli.py`/`main.py`; `route()` only returns a bool
- `models.py` validation · `cli.py` flags/JSON · `router.py` decision chain
- `detach.py` background child (new session, stdin payload, log) · `backends.py`
  VLC/mpv + OS torrent fallback + yt-dlp shim · `preflight.py` HTTP probe
- `torrent/` local torrent package: `config.py` limits, `errors.py` exceptions,
  `selection.py` file choice, `session.py` libtorrent setup/alerts/metadata,
  `reader.py` verified piece reads, `server.py` signed loopback Range server,
  `stream.py` lifecycle and `open_stream()`
- `webview_player.py` OS window · `browser.py` signed loopback proxy ·
  `browser_page.py` player HTML + HLS rewrite · `assets/hls.min.js`
- `tests/` unittest · `scripts/set_version.py` · `scripts/check_bundle_modules.py` · `.github/workflows/build.yml`

## Behavior
YouTube → mpv by default (or VLC when forced with `--vlc`). Direct media/HLS
defaults to VLC-only when VLC is installed; if VLC is missing, fall back to mpv.
When VLC is installed, a close/failure is treated as the end of the attempt (no
mpv/webview fallback) to avoid reopening after intentional close. Cookies/custom
headers use mpv by default because VLC cannot send them. `--vlc` / `--mpv` force a
single player. Embed/watch pages (webstreams) keep the existing webview-window
behavior, with browser fallback as before. Magnets and HTTP(S) `.torrent` URLs →
bundled libtorrent → tokenized loopback HTTP stream, then the same media rules;
the OS torrent handler is only the engine-failure fallback. The CLI detaches by
default; `--no-detach` waits in the terminal. Torrent Range requests wait for slow
pieces instead of returning 503. `kind` is `media|stream|magnet`; `player` is
`auto|vlc|mpv`.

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
`EIGA_MPV`, `EIGA_NO_WEBVIEW=1`.

## Rules
- Keep files small and modular: never dump a large all-in-one file or a long
  do-everything function. Split a module past roughly 300 lines, or whenever it
  mixes distinct responsibilities, into a package of focused modules with a thin
  `__init__.py` facade so callers and tests keep a stable import surface.
- Tests stay offline: mock subprocess/webbrowser/httpx; never launch real playback.
- Keep Windows + Linux compatibility; CI run steps use `bash`.
- Keep the one-file binary lean: the spec excludes OS GTK/WebKitGTK/ICU libraries,
  icon themes, locales and unused pywebview backends. Never re-add them, but
  always keep `libssl`/`libcrypto` for Python and WebKitGTK's GNUTLS stack:
  `gio_modules/libgiognutls.so`, `libgnutls.so` and its dependency chain
  (`hogweed`, `nettle`, `p11-kit`, `idn2`, `unistring`, `tasn1`, `gmp`).
  Removing either TLS stack breaks HTTPS with "TLS support is not available";
  the WebKit failure appears in the window, not the CLI. Also keep Python,
  stdlib extensions, site-packages, `gi`, typelibs (including the explicitly
  collected `WebKit2` and `Soup` typelibs) and `hls.min.js`.
- Do not UPX-compress Windows builds: Wine fails to initialize the compressed
  `python313.dll` before the app starts. Linux binaries may stay UPX-compressed.
- Keep `libtorrent==2.0.14`: later 2.0.x releases dropped macOS 14 and some
  Python 3.10 wheels. Bundle its shared library and hidden imports in the spec.
- Header fidelity: `PlayRequest.header_dict` decodes `Referer`/`Cookie` case-insensitively
  and adds the dedicated fields only once. VLC cannot carry cookies or arbitrary
  headers, so auto mode uses mpv for those requests (unless the user forces VLC);
  mpv and the loopback proxy send them. A media suffix overrides `/watch/`/`/embed/`
  page heuristics.
- HLS detection in the player page must inspect the signed proxy URL's `u` parameter;
  testing the proxy URL string itself misses `.m3u8` because it is query-encoded.
- Version is in `pyproject.toml`, `src/eiga_player/__init__.py` and `uv.lock`;
  `scripts/set_version.py` updates all three. `scripts/check_docs.py`,
  `scripts/check_sdist.py` and `scripts/check_vendored_sync.py` guard docs, sdist and
  vendored-copy drift. Every push to `main` auto-bumps the
  patch from the latest release, tags a commit containing that version, and lets
  the tag run build/publish so two runs cannot race; a pushed `vX.Y.Z` tag forces
  an exact version. The same version
  builds a wheel/sdist and publishes to PyPI via
  OIDC trusted publishing (no stored token). `MANIFEST.in` keeps `hls.min.js` in
  the sdist; `package-data` keeps it in the wheel.
- `webview_available()` must verify the Linux backend before importing/creating
  a pywebview window: `Gtk`/`Gdk` 3.0, then `WebKit2` 4.1 + `Soup` 3.0 with a
  `WebKit2` 4.0 + `Soup` 2.4 fallback. Checking `WebKit` or just `webview` gives
  false results and pywebview prints GTK/Qt tracebacks before falling back.
- The candidate list (`--fallback` / JSON `fallbacks`) is inherited metadata:
  candidates share the primary URL's title/referer/headers/cookies/player. Advance only
  on an eligible detectable failure; a normal player close is success. When VLC is
  selected/available in auto mode, VLC close/failure ends the attempt (no mpv/webview
  fallback) to avoid reopening. The browser handoff is for the final candidate. Never
  add provider-specific URLs here.
- Update README and tests with behavior changes. When vendored into `eiga-cli`,
  sync the changed module there too; `check_vendored_sync.py` reports drift and
  `--strict` turns it into a failure.
