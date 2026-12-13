# -*- mode: python ; coding: utf-8 -*-

import re
import subprocess
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

root = Path(SPECPATH)
is_windows = sys.platform.startswith('win')

libtorrent_datas, libtorrent_binaries, libtorrent_hidden = collect_all('libtorrent')

# There is no embedded webview any more: embed pages use the system browser and
# media uses an external player or the loopback browser player. Excluding these
# keeps GTK/WebKitGTK/Qt and their typelibs out of the binary.
excludes = [
    'tkinter', 'unittest', 'test', 'tests', 'pydoc',
    'webview', 'gi', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6',
]

# Discover package modules from the source tree instead of maintaining a
# hand-written list: a forgotten module produces a binary that fails at import.
hiddenimports = (
    collect_submodules('eiga_player')
    + libtorrent_hidden
    + ['libtorrent']
)
hiddenimports = list(dict.fromkeys(hiddenimports))

a = Analysis(
    [str(root / 'src' / 'eiga_player' / 'main.py')],
    pathex=[str(root / 'src')],
    binaries=libtorrent_binaries,
    datas=[(str(root / 'src' / 'eiga_player' / 'assets' / 'hls.min.js'),
            'eiga_player/assets')] + libtorrent_datas,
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

    # Icon themes, locales and similar host data are not needed by a console
    # program; shipping them again duplicates several MB in the binary.
    def keep_data(item):
        dest = str(item[0]).replace('\\', '/')
        if dest.startswith(('share/icons/', 'share/themes/', 'share/locale/')):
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
        if '/site-packages/' in source or 'lib-dynload' in source or '/lib/python3.' in source:
            return keep_data((name, src, None))
        return False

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
