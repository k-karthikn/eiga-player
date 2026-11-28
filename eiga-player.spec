# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH)
webview_datas, webview_binaries, webview_hidden = collect_all('webview')

a = Analysis(
    ['main.py'],
    pathex=[str(root / 'src')],
    binaries=webview_binaries,
    datas=[(str(root / 'src' / 'eiga_player' / 'assets' / 'hls.min.js'),
            'eiga_player/assets')] + webview_datas,
    hiddenimports=webview_hidden + ['gi', 'webview.platforms.gtk'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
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
    strip=False,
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
