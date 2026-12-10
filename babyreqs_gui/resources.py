"""Loading helpers for the image assets shipped with the GUI.

The assets are package data (see ``[tool.setuptools.package-data]`` in
``pyproject.toml``) and are included in the PyInstaller bundle as well, so the
same lookup works from a source checkout, an installed wheel and a frozen
application.
"""

from __future__ import annotations

from importlib import resources

import wx

_ASSET_PACKAGE = "babyreqs_gui"
_ASSET_DIR = "assets"
_ICON_NAME = "babyreqs-icon.png"
_LOGO_NAME = "babyreqs-logo.png"


def _asset(name: str):
    return resources.files(_ASSET_PACKAGE).joinpath(_ASSET_DIR).joinpath(name)


def load_icon(name: str = _ICON_NAME) -> wx.Icon:
    """Return the application icon, or an invalid ``wx.Icon`` if missing."""

    with resources.as_file(_asset(name)) as path:
        return wx.Icon(str(path), wx.BITMAP_TYPE_PNG)


def load_bitmap(name: str = _LOGO_NAME, size: int | None = None) -> wx.Bitmap:
    """Return an asset as a bitmap, optionally scaled to ``size`` pixels."""

    with resources.as_file(_asset(name)) as path:
        image = wx.Image(str(path), wx.BITMAP_TYPE_PNG)
    if not image.IsOk():
        return wx.Bitmap()
    if size and image.GetWidth() != size:
        image = image.Scale(size, size, wx.IMAGE_QUALITY_HIGH)
    return wx.Bitmap(image)
