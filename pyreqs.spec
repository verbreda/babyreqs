# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build spec for the pyreqs desktop application.

Build a self-contained, Python-free bundle with::

    pip install ".[gui,math]" pyinstaller
    pyinstaller --noconfirm pyreqs.spec

Output (in ``dist/``):

* Windows: ``pyreqs/pyreqs.exe``
* macOS:   ``pyreqs.app``
* Linux:   ``pyreqs/pyreqs``

The GUI toolkit (wxPython) is collected in full because it relies on data files
and dynamically imported submodules that static analysis alone will miss.
"""

import sys

from PyInstaller.utils.hooks import collect_all

# wxPython ships data files and imports many submodules dynamically.
wx_datas, wx_binaries, wx_hiddenimports = collect_all("wx")

a = Analysis(
    ["pyreqs.py"],
    pathex=[],
    binaries=wx_binaries,
    datas=wx_datas,
    hiddenimports=wx_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
        "IPython",
        "notebook",
        "pytest",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="pyreqs",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="pyreqs",
)

# A macOS ``.app`` bundle is only meaningful (and only accepted) on macOS.
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="pyreqs.app",
        icon=None,
        bundle_identifier="org.pyreqs.editor",
    )
