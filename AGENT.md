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
- `tests/` unittest · `scripts/set_version.py` · `.github/workflows/build.yml`

## Behavior
YouTube → mpv. Other URLs → VLC → mpv → webview window. Embed/watch pages load
directly in that window; direct media/HLS uses the loopback `<video>` proxy. Magnets
and HTTP(S) `.torrent` URLs → bundled libtorrent → tokenized loopback HTTP stream →
VLC/mpv/window; the OS torrent handler is only the engine-failure fallback. System
browser only if webview fails. The CLI detaches by default; `--no-detach` waits in
the terminal. Torrent Range requests wait for slow pieces instead of returning 503.
`kind` is `media|stream|magnet`; there is no `mode` flag.

## Commands
```bash
uv sync
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m compileall -q src
uv run --with build python -m build   # wheel + sdist in dist/
uv run pyinstaller --clean --noconfirm eiga-player.spec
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
- Version is in `pyproject.toml` and `src/eiga_player/__init__.py`;
  `scripts/set_version.py` updates both. Every push to `main` auto-bumps the patch
  from the latest release and publishes assets; a pushed `vX.Y.Z` tag forces an
  exact version. The same version builds a wheel/sdist and publishes to PyPI via
  OIDC trusted publishing (no stored token). `MANIFEST.in` keeps `hls.min.js` in
  the sdist; `package-data` keeps it in the wheel.
- `webview_available()` must verify the Linux backend before importing/creating
  a pywebview window: `Gtk`/`Gdk` 3.0, then `WebKit2` 4.1 + `Soup` 3.0 with a
  `WebKit2` 4.0 + `Soup` 2.4 fallback. Checking `WebKit` or just `webview` gives
  false results and pywebview prints GTK/Qt tracebacks before falling back.
- The candidate list (`--fallback` / JSON `fallbacks`) is inherited metadata:
  candidates share the primary URL's title/referer/headers/cookies. Advance only
  on a detectable failure; a normal player close is success and the browser
  handoff is for the final candidate. Never add provider-specific URLs here.
- Update README and tests with behavior changes. When vendored into `eiga-cli`,
  sync the changed module there too.
