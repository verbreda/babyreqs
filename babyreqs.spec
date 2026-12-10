# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build spec for the babyreqs desktop application.

Build a self-contained, Python-free bundle with::

    pip install ".[gui,math]" pyinstaller
    pyinstaller --noconfirm babyreqs.spec

Output (in ``dist/``):

* Windows: ``babyreqs/babyreqs.exe``
* macOS:   ``babyreqs.app``
* Linux:   ``babyreqs/babyreqs``

The GUI toolkit (wxPython) is collected in full because it relies on data files
and dynamically imported submodules that static analysis alone will miss.
"""

import sys

from PyInstaller.utils.hooks import collect_all

# wxPython ships data files and imports many submodules dynamically.
wx_datas, wx_binaries, wx_hiddenimports = collect_all("wx")

a = Analysis(
    ["babyreqs.py"],
    pathex=[],
    binaries=wx_binaries,
    datas=wx_datas + [("babyreqs_gui/assets", "babyreqs_gui/assets")],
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
    name="babyreqs",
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
    icon="babyreqs_gui/assets/babyreqs.ico" if sys.platform == "win32" else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="babyreqs",
)

# A macOS ``.app`` bundle is only meaningful (and only accepted) on macOS.
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="babyreqs.app",
        icon="babyreqs_gui/assets/babyreqs.icns",
        bundle_identifier="org.babyreqs.editor",
    )
