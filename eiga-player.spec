# -*- mode: python ; coding: utf-8 -*-

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH)
is_windows = sys.platform.startswith('win')

webview_datas, webview_binaries, webview_hidden = collect_all('webview')

# pywebview ships backends for every OS. Keep only the ones this build can use.
platforms = {'edgechromium', 'winforms', 'win32', 'mshtml'} if is_windows else {'gtk'}
unused_platforms = {'cef', 'cocoa', 'qt'} | (
    {'gtk'} if is_windows else {'edgechromium', 'winforms', 'win32', 'mshtml'}
)

def keep_hidden(name):
    if not name.startswith('webview.platforms.'):
        return True
    return name.split('.')[2] in platforms

webview_hidden = [name for name in webview_hidden if keep_hidden(name)]

excludes = ['tkinter', 'unittest', 'test', 'tests', 'pydoc']
excludes += [f'webview.platforms.{name}' for name in sorted(unused_platforms)]

hiddenimports = webview_hidden + [f'webview.platforms.{p}' for p in sorted(platforms)]
if not is_windows:
    hiddenimports.append('gi')

a = Analysis(
    ['main.py'],
    pathex=[str(root / 'src')],
    binaries=webview_binaries,
    datas=[(str(root / 'src' / 'eiga_player' / 'assets' / 'hls.min.js'),
            'eiga_player/assets')] + webview_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

if not is_windows:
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
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
