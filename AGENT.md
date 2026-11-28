# AGENT.md — eiga-player

Standalone Windows/Linux URL player. One URL in → VLC, mpv, or a native webview
player window. No scraping, no bundled browser/player engine, no companion app.

## Layout
- `main.py` (PyInstaller entry), `src/eiga_player/`: implementation
- `models.py` validation · `cli.py` flags/JSON · `router.py` decision chain
- `backends.py` VLC/mpv + yt-dlp shim · `preflight.py` HTTP probe
- `webview_player.py` OS window · `browser.py` signed loopback proxy · `assets/hls.min.js`
- `tests/` unittest · `scripts/set_version.py` · `.github/workflows/build.yml`

## Behavior
YouTube → mpv. Other URLs → VLC → mpv → webview window. Embed/watch pages load
directly in that window; direct media/HLS uses the loopback `<video>` proxy. Magnets
→ OS torrent handler. System browser only if webview fails. `kind` is
`media|stream|magnet`; there is no `mode` flag.

## Commands
```bash
uv sync
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m compileall -q main.py src
uv run pyinstaller --clean --noconfirm eiga-player.spec
```
Binary: `dist/eiga-player` / `dist/eiga-player.exe`. Overrides: `EIGA_VLC`,
`EIGA_MPV`, `EIGA_NO_WEBVIEW=1`.

## Rules
- Tests stay offline: mock subprocess/webbrowser/httpx; never launch real playback.
- Keep Windows + Linux compatibility; CI run steps use `bash`.
- Keep the one-file binary lean: the spec excludes OS GTK/WebKitGTK/ICU libraries,
  icon themes, locales and unused pywebview backends. Never re-add them, but
  always keep `libssl`/`libcrypto` for Python and WebKitGTK's GNUTLS stack:
  `gio_modules/libgiognutls.so`, `libgnutls.so` and its dependency chain
  (`hogweed`, `nettle`, `p11-kit`, `idn2`, `unistring`, `tasn1`, `gmp`).
  Removing either TLS stack breaks HTTPS with "TLS support is not available";
  the WebKit failure appears in the window, not the CLI. Also keep Python,
  stdlib extensions, site-packages, `gi`, typelibs and `hls.min.js`.
- Do not UPX-compress Windows builds: Wine fails to initialize the compressed
  `python314.dll` before the app starts. Linux binaries may stay UPX-compressed.
- Version is in `pyproject.toml` and `src/eiga_player/__init__.py`;
  `scripts/set_version.py` updates both. Every push to `main` auto-bumps the patch
  from the latest release and publishes assets; a pushed `vX.Y.Z` tag forces an
  exact version.
- Update README and tests with behavior changes. Do not modify `eiga-cli`.
