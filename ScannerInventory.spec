# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('/home/cipher/Downloads/scanner-inventory/inventory_template.xlsx', '.'), ('/home/cipher/Downloads/scanner-inventory/build/obf/pyarmor_runtime_000000', 'pyarmor_runtime_000000')]
binaries = []
hiddenimports = ['openpyxl', 'excel_store', 'tkinter', '_tkinter', 'tkinter.ttk', 'tkinter.filedialog', 'tkinter.messagebox']
tmp_ret = collect_all('tkinter')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['/home/cipher/Downloads/scanner-inventory/build/obf/app.py'],
    pathex=['/home/cipher/Downloads/scanner-inventory/build/obf', '/home/cipher/Downloads/scanner-inventory/build/obf'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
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
    name='ScannerInventory',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
