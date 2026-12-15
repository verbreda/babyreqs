"""Startup splash screen built from the application logo."""

from __future__ import annotations

import wx
import wx.adv

from babyreqs_core import VERSION

from .constants import APP_SUBTITLE
from .resources import load_bitmap

SPLASH_SIZE = (560, 380)
SPLASH_DURATION_MS = 1600

# Match the artwork's flat cream background so the transparent logo blends in
# even on platforms that ignore the bitmap's alpha channel when drawing.
_BACKGROUND = wx.Colour(251, 250, 246)
_CAPTION_COLOUR = wx.Colour(30, 62, 50)


def build_splash_bitmap() -> wx.Bitmap:
    """Compose the splash artwork: logo plus the product subtitle."""

    width, height = SPLASH_SIZE
    bitmap = wx.Bitmap(width, height)
    dc = wx.MemoryDC(bitmap)
    dc.SetBackground(wx.Brush(_BACKGROUND))
    dc.Clear()

    logo = load_bitmap("babyreqs-logo.png", 300)
    if logo.IsOk():
        dc.DrawBitmap(logo, (width - logo.GetWidth()) // 2, 16, True)

    font = dc.GetFont()
    font.SetPointSize(font.GetPointSize() + 2)
    font.MakeBold()
    dc.SetFont(font)
    dc.SetTextForeground(_CAPTION_COLOUR)

    version_text = f"Version {VERSION}"
    version_font = wx.Font(font)
    version_font.SetPointSize(max(8, font.GetPointSize() - 3))
    dc.SetFont(version_font)
    version_width, version_height = dc.GetTextExtent(version_text)
    version_y = height - version_height - 14
    dc.DrawText(version_text, (width - version_width) // 2, version_y)

    dc.SetFont(font)
    text_width, text_height = dc.GetTextExtent(APP_SUBTITLE)
    dc.DrawText(APP_SUBTITLE, (width - text_width) // 2, version_y - text_height - 6)

    dc.SelectObject(wx.NullBitmap)
    return bitmap


def show_splash() -> wx.adv.SplashScreen:
    """Show the splash screen; the caller closes it and reveals the main window."""

    return wx.adv.SplashScreen(
        build_splash_bitmap(),
        wx.adv.SPLASH_CENTRE_ON_SCREEN | wx.adv.SPLASH_NO_TIMEOUT,
        0,
        None,
    )
