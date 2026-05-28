# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

root = Path.cwd()

block_cipher = None

added_datas = [
    (str(root / 'config' / 'config.example.yaml'), 'config'),
    (str(root / 'windows_dist' / 'README_WINDOWS.md'), '.'),
    (str(root / 'windows_dist' / 'assets' / 'ai_news_logo.png'), 'windows_dist/assets'),
    (str(root / 'windows_dist' / 'assets' / 'ai_news_logo.ico'), 'windows_dist/assets'),
]

hiddenimports = [
    'apscheduler.schedulers.background',
    'apscheduler.triggers.cron',
    'requests',
    'yaml',
    'dateutil',
    'ddgs',
    'wcferry',
    'wxauto',
]

hiddenimports += collect_submodules('wcferry')
hiddenimports += collect_submodules('wxauto')
added_datas += collect_data_files('wcferry')
added_datas += collect_data_files('wxauto')
added_binaries = collect_dynamic_libs('wcferry')

a = Analysis(
    [str(root / 'windows_dist' / 'desktop_app.py')],
    pathex=[str(root)],
    binaries=added_binaries,
    datas=added_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='AI-News-Tracker',
    icon=str(root / 'windows_dist' / 'assets' / 'ai_news_logo.ico'),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='AI-News-Tracker',
)
