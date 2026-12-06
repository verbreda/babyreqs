#!/usr/bin/env python3
"""pyreqs graphical requirements editor.

The GUI depends on wxPython; headless commands should use ``pyreqs_cli`` and
the ``pyreqs_core`` package instead.

The window implementation lives in the :mod:`pyreqs_gui` package.  This module
keeps the dependency check and the command-line entry point.
"""

from __future__ import annotations

import sys

MIN_PYTHON = (3, 9)
REQUIRED_PYTHON_PACKAGES = {
    "wx": "wxPython",
    "yaml": "PyYAML",
}


def _runtime_check() -> None:
    """Fail fast with clear messages for unsupported runtime environments."""
    if sys.version_info < MIN_PYTHON:
        current = ".".join(str(part) for part in sys.version_info[:3])
        required = ".".join(str(part) for part in MIN_PYTHON)
        sys.stderr.write(f"pyreqs requires Python {required}+ (found {current}).\n")
        raise SystemExit(1)

    missing = []
    for module_name, package_name in REQUIRED_PYTHON_PACKAGES.items():
        try:
            __import__(module_name)
        except Exception as exc:
            missing.append(f"  - {package_name} (import {module_name!r} failed: {exc})")

    if missing:
        sys.stderr.write(
            "pyreqs is missing required Python dependencies:\n"
            + "\n".join(missing)
            + "\n\nThe graphical editor is an optional extra. Install it with:\n"
            + "  pip install \"pyreqs[gui]\"\n"
            + "\nFor the headless CLI alone:\n"
            + "  pip install pyreqs\n"
        )
        raise SystemExit(1)

    import shutil

    if shutil.which("git") is None:
        sys.stderr.write("pyreqs requires git to be installed and available on PATH.\n")
        raise SystemExit(1)


_runtime_check()

import wx

from pyreqs_gui import RequirementsEditor


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    app = wx.App(False)
    # wxGTK occasionally emits a harmless debug message when the menu bar gets
    # a spurious focus-out event (e.g. on the first click into the grid).  Keep
    # warnings and errors, but hide debug-level noise.
    wx.Log.SetLogLevel(wx.LOG_Warning)
    frame = RequirementsEditor(initial_repo_path=args[0] if args else None)
    frame.Show()
    app.MainLoop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
