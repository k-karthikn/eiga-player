# -*- mode: python ; coding: utf-8 -*-

import re
import subprocess
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH)
is_windows = sys.platform.startswith('win')

# pywebview ships backends for every OS. Keep only the ones this build can use.
platforms = {'edgechromium', 'winforms', 'win32', 'mshtml'} if is_windows else {'gtk'}
unused_platforms = {'cef', 'cocoa', 'qt'} | (
    {'gtk'} if is_windows else {'edgechromium', 'winforms', 'win32', 'mshtml'}
)

def keep_hidden(name):
    if not name.startswith('webview.platforms.'):
        return True
    return name.split('.')[2] in platforms

# Filter during collection so unsupported backends (for example Android) are
# never imported, instead of warning and then being dropped afterwards.
webview_datas, webview_binaries, webview_hidden = collect_all(
    'webview', filter_submodules=keep_hidden, on_error='ignore')
libtorrent_datas, libtorrent_binaries, libtorrent_hidden = collect_all('libtorrent')
webview_hidden = [name for name in webview_hidden if keep_hidden(name)]

excludes = ['tkinter', 'unittest', 'test', 'tests', 'pydoc']
excludes += [f'webview.platforms.{name}' for name in sorted(unused_platforms)]

hiddenimports = (webview_hidden + libtorrent_hidden
                 + [f'webview.platforms.{p}' for p in sorted(platforms)] + ['libtorrent'])
if not is_windows:
    hiddenimports.append('gi')

# PyInstaller has gi hooks for Gtk/Gdk but not for WebKit2 or Soup. Collect only
# the first available typelib version for each namespace; the OS shared libraries
# stay external. Probe first so unavailable legacy versions do not emit warnings.
gi_typelib_datas = []
if not is_windows:
    from PyInstaller.utils.hooks.gi import get_gi_typelibs

    def run_python_probe(code):
        try:
            return subprocess.run(
                [sys.executable, '-c', code], stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, check=False).returncode == 0
        except OSError:
            return False

    def gi_typelib_available(namespace, version):
        return run_python_probe(
            f"import gi; gi.require_version({namespace!r}, {version!r})")

    # JavaScriptCore has no PyInstaller module hook, so adding it as a hidden
    # import only produces an error. Its typelib is still collected as data.
    skip_gi_hidden = {'gi.repository.JavaScriptCore'}

    for namespace, versions in (('WebKit2', ('4.1', '4.0')),
                                ('Soup', ('3.0', '2.4'))):
        for version in versions:
            if not gi_typelib_available(namespace, version):
                continue
            try:
                _, datas, hidden = get_gi_typelibs(namespace, version)
            except Exception:
                continue
            for item in datas:
                if item not in gi_typelib_datas:
                    gi_typelib_datas.append(item)
            for name in hidden:
                if name not in hiddenimports and name not in skip_gi_hidden:
                    hiddenimports.append(name)
            break

# The PyInstaller entry now lives inside the importable package.
package_modules = [
    'eiga_player', 'eiga_player.cli', 'eiga_player.main', 'eiga_player.models',
    'eiga_player.router', 'eiga_player.preflight', 'eiga_player.backends',
    'eiga_player.detach', 'eiga_player.browser', 'eiga_player.browser_page',
    'eiga_player.torrent', 'eiga_player.torrent.config',
    'eiga_player.torrent.errors', 'eiga_player.torrent.reader',
    'eiga_player.torrent.selection', 'eiga_player.torrent.server',
    'eiga_player.torrent.session', 'eiga_player.torrent.stream',
    'eiga_player.webview_player',
]
for module in package_modules:
    if module not in hiddenimports:
        hiddenimports.append(module)

a = Analysis(
    [str(root / 'src' / 'eiga_player' / 'main.py')],
    pathex=[str(root / 'src')],
    binaries=webview_binaries + libtorrent_binaries,
    datas=[(str(root / 'src' / 'eiga_player' / 'assets' / 'hls.min.js'),
            'eiga_player/assets')] + webview_datas + libtorrent_datas + gi_typelib_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

if not is_windows:
    # Determine the exact OpenSSL libraries linked by this Python's _ssl module.
    # Keeping all libssl/libcrypto variants adds several unnecessary MB.
    needed_ssl_libs = set()
    for dest, src, _ in a.binaries:
        if not Path(str(dest)).name.startswith('_ssl'):
            continue
        try:
            output = subprocess.check_output(
                ['ldd', str(src)], text=True, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            continue
        for line in output.splitlines():
            match = re.match(r'\s*(\S+)\s*=>', line)
            if match:
                lib = Path(match.group(1)).name
                if lib.startswith(('libssl.so', 'libcrypto.so')):
                    needed_ssl_libs.add(lib)
    if not needed_ssl_libs:
        needed_ssl_libs = {
            'libssl.so.3', 'libcrypto.so.3', 'libssl.so.4', 'libcrypto.so.4',
        }

    # GTK/WebKitGTK, ICU and icon themes are OS dependencies already installed
    # for the native window. Shipping them again duplicates ~65 MB in the binary.
    # Keep Python, stdlib extensions, site-packages, gi bindings and typelibs.
    def keep_data(item):
        dest = str(item[0]).replace('\\', '/')
        if dest.startswith(('share/icons/', 'share/themes/', 'share/locale/')):
            return False
        if dest.startswith('webview/lib/'):  # Windows WebView2 DLL, useless on Linux
            return False
        return True

    def keep_binary(item):
        dest, src, _ = item
        name = str(dest)
        source = str(src).replace('\\', '/')
        if name.startswith('libpython'):
            return True
        # Python's _ssl extension needs these at runtime. Dropping them makes
        # yt-dlp fail with "TLS support is not available" on cleaner Linux hosts.
        if name.startswith(('libssl.so', 'libcrypto.so')):
            return name in needed_ssl_libs
        # WebKitGTK's network process gets HTTPS from GIO's GNUTLS module.
        # Without these it uses GDummyTlsBackend and pages show
        # "TLS support is not available" inside the player window.
        if name.startswith((
            'gio_modules/', 'libgnutls.so', 'libhogweed.so', 'libnettle.so',
            'libp11-kit.so', 'libidn2.so', 'libunistring.so', 'libtasn1.so',
            'libgmp.so',
        )):
            return True
        if '/site-packages/' in source or 'lib-dynload' in source or '/lib/python3.' in source:
            return keep_data((name, src, None))
        return name.startswith('gi/')

    a.binaries = [item for item in a.binaries if keep_binary(item)]
    a.datas = [item for item in a.datas if keep_data(item)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='eiga-player',
    debug=False,
    bootloader_ignore_signals=False,
    strip=not is_windows,  # Windows Python DLL breaks when stripped
    # UPX-compressing python313.dll makes Wine fail with "DLL initialization
    # failed". Real Windows tolerates it, but the release should also run under
    # Wine, so leave Windows binaries uncompressed.
    upx=not is_windows,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
