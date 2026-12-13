# eiga-player

eiga-player is a **standalone tool built to handle different links and URLs in one
place**. Give it a URL (or a JSON request) and it picks the right way to play it: an
external player you already have, your own browser, or its built-in loopback browser
player. It works on both **Windows and Linux**.

You supply the URL — the tool does not scrape sites, search catalogues, or choose
releases. It handles direct media files, HLS playlists, YouTube links, embed/watch
pages, magnet links and `.torrent` URLs, including the headers, referer and cookies
those URLs often need.

## What it handles

1. **YouTube links** → mpv, always, with yt-dlp support built in. A saved default
   is ignored for YouTube; use `--vlc` if you really want another player. When mpv
   is not installed, the page opens in your browser.
2. **Direct media / HLS URLs** → the players installed on your machine that can
   send the request's headers, in priority order (VLC, mpv, then any other player
   found). If more than one can play it and you have not chosen yet, eiga-player
   asks which to use. Players that cannot carry the request's metadata are
   skipped: VLC cannot send a `Cookie` header or arbitrary headers, so those
   requests go to mpv or a player that can.
3. **Embed / watch pages (webstreams)** → opened in your system browser. It
   already has the codecs, DRM, ad blocking and site-specific quirks that a
   bundled window would have to imitate. Pages are detected from `/embed/`,
   `/watch`, `#watch`, `.html`, `embed.` hosts and similar; use `--kind stream`
   if a site's URL needs help.
4. **Magnet links and `.torrent` URLs** → streamed locally through the bundled
   libtorrent engine, then played as a normal local media URL using the same
   player rules. Your OS torrent handler is used only if local streaming or
   playback fails.
5. **Candidate list:** repeat `--fallback URL` (or pass `fallbacks` / `candidates`
   in JSON) to try alternate URLs in order. All candidates inherit the request's
   title, referer, headers, cookies and player choice. Only a detectable failure
   advances to the next candidate. Magnets, `.torrent` URLs and YouTube links
   always use their single-URL behavior.

No browser or media player is bundled — the tool uses what your system already has.
A BSD-licensed `libtorrent` engine is bundled for torrent playback.

## Choosing a player

eiga-player never guesses silently when it has a real choice to offer. Four
sources decide, most specific first:

| Priority | Source | How to use it |
| --- | --- | --- |
| 1 | This run only | `--player NAME` (or the `--vlc` / `--mpv` aliases), or `"player"` in JSON |
| 2 | Your saved default | `eiga-player --default-player NAME` |
| 3 | The menu | Shown automatically when no default is saved and more than one target can play the URL |
| 4 | Built-in order | VLC → mpv → other players → browser |

Manage the saved default from the command line:

```bash
eiga-player --default-player mpv     # save mpv as the default
eiga-player --default-player vlc     # save VLC instead
eiga-player --default-player none    # remove it; the menu comes back
eiga-player --show-config            # print the file and what it contains
```

The file is plain TOML, one key, and can be edited by hand:

```toml
# ~/.config/eiga-player/config.toml  (Linux)
# %APPDATA%\eiga-player\config.toml  (Windows)
default_player = "mpv"
```

Rules that keep this predictable:

- **YouTube always uses mpv**, whatever the saved default says.
- **Embed pages always go to the browser**, so no menu appears for them.
- A saved default is **only used when it can actually play** the URL. Uninstalling
  VLC makes a saved `vlc` fall back to the normal rules (with a one-line warning)
  instead of failing.
- **The menu lists every target that can play this URL**, including the browser.
  If you name a target that cannot — `--player vlc` on a request with cookies, for
  example — eiga-player explains why and asks again.
- **Nothing is remembered automatically.** Picking from the menu affects that run
  only; saving is always an explicit `--default-player`.
- The menu is skipped when only one target can play the URL, when `--no-ask` is
  given, when `EIGA_NO_PROMPT=1` is set, when input comes from `--json`, or when
  no terminal is available. `--ask` shows it even if a default is saved.
- The menu is written to stdout and the answer is read from the terminal
  (`/dev/tty`, `CONIN$` on Windows), so `--json -` can still occupy stdin.

Other players are detected, not assumed: mpv, VLC, MPlayer, FFplay, GStreamer
`gst-play`, SMPlayer, Celluloid, Haruna, Totem, Parole, Dragon Player, and
PotPlayer / MPC-HC / Windows Media Player / IINA on the platforms where they
exist. Registry and portable installs are found through `EIGA_<NAME>` overrides
(see below). Players beyond VLC and mpv are driven on a best-effort basis: a clean
exit counts as success because their output is not standardised.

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

# Pick a player for one run, or save a default
eiga-player --player mpv "https://example.com/movie.mp4"
eiga-player --default-player mpv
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
| `player` | `auto` (default), `browser`, or any player key such as `vlc` or `mpv` |
| `fallbacks` / `candidates` | Ordered alternate URLs tried when the previous candidate fails |
| `timeout` | Seconds before the player or browser player stops; `0` = until you close it |
| `verbose` | Show local proxy request logs |

Exit codes: `0` playback started (or played in the foreground), `1` background
start failed or every option failed, `2` bad input, `130` interrupted.

`--timeout` is handy for automation and testing; normal interactive use should leave
it at `0` and close the window yourself.

## Flags

```
usage: eiga-player [-h] [--json PATH] [--title TITLE] [--referer REFERER]
                   [--header NAME: VALUE] [--cookies COOKIES] [--fallback URL]
                   [--kind {media,stream,magnet}] [--player NAME | --vlc |
                   --mpv] [--default-player NAME] [--show-config] [--ask |
                   --no-ask] [--timeout SECONDS] [--verbose] [--no-detach]
                   [--detach] [--version]
                   [url]
```

`--player` takes `auto`, `browser` or a player name; `--vlc` and `--mpv` are the
shorthand you are most likely to want. `--default-player` saves the choice for
later (`none` removes it) and `--show-config` prints where it is stored.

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
HTTP `Range` support. **Seeking works** in VLC, mpv and the browser player: a seek makes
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

Players are found on `PATH` and in common install locations. You can force a
specific binary with an environment variable named after the player:

```bash
EIGA_VLC=/path/to/vlc            # force a VLC executable
EIGA_MPV=/path/to/mpv            # force an mpv executable
EIGA_FFPLAY=/path/to/ffplay      # same idea for every other registered player
EIGA_CONFIG=/path/to/config.toml # use a different preference file
EIGA_NO_PROMPT=1                 # never show the player menu
```

VLC cannot receive a `Cookie` header or arbitrary headers from the command line, so
eiga-player skips it when `--cookies` or `--header` extras are supplied; mpv (and
other players that declare header support) can send them.

No GTK, WebKitGTK or WebView2 runtime is needed: embed pages use your installed
browser, and direct media is played by an external player or by the loopback
browser player.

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
includes Python, yt-dlp, httpx, hls.js and libtorrent; it does **not** bundle VLC,
mpv or a browser. The same source also builds a wheel
and sdist with `uv build`; `python scripts/check_sdist.py` installs the sdist in a
clean virtual environment and verifies the bundled `hls.js` asset. Installing the
package provides both `import eiga_player` and the `eiga-player` command.

## Releases and version bumps

**Every push to `main` publishes a release automatically.** The release workflow
first runs the full verification suite, then reads the latest published release,
bumps the patch (`v0.2.14` → `v0.2.15`), commits the version files, pushes a tag for
that commit, and builds/publishes in the same run. The tagged source, binary, wheel
and sdist therefore report the same version. Existing tags (including orphan tags
left by an interrupted release) are skipped, so a retry never reuses a tag.

To bump more than the patch, set the source version before pushing
(`python scripts/set_version.py 0.3.0`) and the resolver keeps it because it is
ahead of the latest release. To release an exact version instead, push a tag:

```bash
git tag v0.3.0
git push origin v0.3.0
```

or run the Release workflow manually:

```bash
gh workflow run release.yml --field version=0.3.0
```

Re-running a tag (for example after an interrupted build) recreates the release
assets and their `SHA256SUMS`. PyPI uploads do **not** skip existing versions: an
already-published version fails loudly instead of being silently ignored.

A release contains `eiga-player-0.2.15-linux-x86_64`,
`eiga-player-0.2.15-windows-x86_64.exe` and `SHA256SUMS`, and the binary reports
`eiga-player 0.2.15`.

The workflows are split by responsibility: `ci.yml` verifies pull requests through
the reusable `verify.yml`; `build-binaries.yml` is the reusable Linux/Windows matrix
build; and `release.yml` orchestrates verify → version bump/tag → build → GitHub
Release → PyPI.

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
