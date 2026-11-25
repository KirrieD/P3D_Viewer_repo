# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

root = Path(SPECPATH)
runtime_files = [
    'embedded_configs.py', 'cpp_parser.py', 'p3d_proxy_parser.py', 'proxy_index.py',
    'blender_package_bridge.py',
]
stock_proxies = ('backpack_1.p3d', 'chemlight.p3d', 'walkietalkie.p3d')

a = Analysis(
    [str(root / 'p3d_viewer.py')],
    pathex=[],
    binaries=[],
    datas=[(str(root / name), '.') for name in runtime_files] + [
        (str(root / '_internal' / 'proxies' / name), 'proxies') for name in stock_proxies
    ],
    hiddenimports=[],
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
    [],
    exclude_binaries=True,
    name='P3D_Viewer_repo',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(root / 'icon.ico')],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='P3D_Viewer_repo',
)
