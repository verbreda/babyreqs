"""Custom grid cell renderers and colour helpers."""

from __future__ import annotations

import hashlib

import wx
import wx.grid as gridlib
import wx.html

from babyreqs_core import markdown_to_plain, render_markdown_html


def _as_wx_colour(hex_value: str) -> wx.Colour:
    return wx.Colour(
        int(hex_value[1:3], 16),
        int(hex_value[3:5], 16),
        int(hex_value[5:7], 16),
    )


def _readable_text_colour(background: wx.Colour) -> wx.Colour:
    """Return a high-contrast text colour for ``background``."""
    red, green, blue = background.GetRed(), background.GetGreen(), background.GetBlue()
    luminance = 0.299 * red + 0.587 * green + 0.114 * blue
    return wx.Colour(255, 255, 255) if luminance < 128 else wx.Colour(31, 35, 40)

class MultilineGridCellRenderer(gridlib.GridCellStringRenderer):
    """Draw newline-separated cell values with one entry per line."""

    def GetBestSize(self, grid, attr, dc, row, col):
        value = grid.GetCellValue(row, col)
        dc.SetFont(attr.GetFont() if attr else grid.GetDefaultCellFont())
        lines = value.splitlines() or [""]
        width = max(dc.GetTextExtent(line)[0] for line in lines)
        height = sum(dc.GetTextExtent(line)[1] for line in lines) + 4
        return wx.Size(width + 8, height)

    def Draw(self, grid, attr, dc, rect, row, col, isSelected):
        value = grid.GetCellValue(row, col)
        if "\n" not in value:
            super().Draw(grid, attr, dc, rect, row, col, isSelected)
            return

        dc.SetClippingRegion(rect)
        try:
            bg = attr.GetBackgroundColour() if attr and attr.HasBackgroundColour() else grid.GetDefaultCellBackgroundColour()
            if isSelected:
                bg = wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHT)
            dc.SetBackgroundMode(wx.SOLID)
            dc.SetBrush(wx.Brush(bg))
            dc.SetPen(wx.TRANSPARENT_PEN)
            dc.DrawRectangle(rect)

            font = attr.GetFont() if attr and attr.HasFont() else grid.GetDefaultCellFont()
            dc.SetFont(font)
            dc.SetBackgroundMode(wx.TRANSPARENT)
            dc.SetTextForeground(_readable_text_colour(bg))

            line_h = dc.GetCharHeight() + 2
            y = rect.y + 2
            for line in value.splitlines():
                if y + line_h > rect.GetBottom() + 1:
                    break
                dc.DrawText(line, rect.x + 2, y)
                y += line_h
        finally:
            dc.DestroyClippingRegion()

    def Clone(self):
        return MultilineGridCellRenderer()


class MarkdownGridCellRenderer(gridlib.GridCellRenderer):
    """Render markdown-ish content in grid cells, including simple math images."""

    def __init__(self, owner: "RequirementsEditor"):
        super().__init__()
        self.owner = owner
        self._html = wx.html.HtmlDCRenderer()

    def Clone(self):
        return MarkdownGridCellRenderer(self.owner)

    def Draw(self, grid, attr, dc, rect, row, col, isSelected):
        dc.SetClippingRegion(rect)
        try:
            bg = attr.GetBackgroundColour() if attr and attr.HasBackgroundColour() else grid.GetDefaultCellBackgroundColour()
            if isSelected:
                bg = wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHT)
            dc.SetBackgroundMode(wx.SOLID)
            dc.SetBrush(wx.Brush(bg))
            dc.SetPen(wx.TRANSPARENT_PEN)
            dc.DrawRectangle(rect)

            text = grid.GetCellValue(row, col)
            display = text.strip()
            if not display:
                return

            plain_fallback = markdown_to_plain(display)
            text_colour = _readable_text_colour(bg)
            fg_hex = f"#{text_colour.GetRed():02X}{text_colour.GetGreen():02X}{text_colour.GetBlue():02X}"
            bg_hex = f"#{bg.GetRed():02X}{bg.GetGreen():02X}{bg.GetBlue():02X}"
            html_text = render_markdown_html(display, fg_override=fg_hex)
            if not html_text:
                return

            # Cache rendered bitmap by content+size/bg for responsiveness.
            key = (
                hashlib.sha1(display.encode("utf-8")).hexdigest(),
                rect.width,
                rect.height,
                isSelected,
                fg_hex,
                bg_hex,
            )
            bmp = self.owner._md_cell_cache.get(key)
            if bmp is not None:
                self.owner._md_cell_cache.move_to_end(key)
            if bmp is None:
                bmp = wx.Bitmap(max(1, rect.width), max(1, rect.height))
                mdc = wx.MemoryDC(bmp)
                try:
                    mdc.SetBackground(wx.Brush(bg))
                    mdc.Clear()
                    mdc.SetTextForeground(text_colour)
                    self._html.SetDC(mdc)
                    self._html.SetStandardFonts(10, "Sans Serif")
                    self._html.SetSize(max(1, rect.width - 8), max(1, rect.height - 6))
                    self._html.SetHtmlText(html_text)
                    self._html.Render(4, 3)
                except Exception:
                    mdc.Clear()
                    mdc.SetTextForeground(_readable_text_colour(bg))
                    mdc.DrawLabel(plain_fallback, wx.Rect(4, 3, max(1, rect.width - 8), max(1, rect.height - 6)), wx.ALIGN_LEFT | wx.ALIGN_TOP)
                finally:
                    mdc.SelectObject(wx.NullBitmap)
                self.owner._md_cell_cache[key] = bmp
                while len(self.owner._md_cell_cache) > 500:
                    self.owner._md_cell_cache.popitem(last=False)
            dc.DrawBitmap(bmp, rect.x, rect.y, False)
        finally:
            dc.DestroyClippingRegion()

    def GetBestSize(self, grid, attr, dc, row, col):
        text = grid.GetCellValue(row, col)
        if not text.strip():
            return wx.Size(40, grid.GetDefaultRowSize())
        # Heuristic: markdown can be taller; estimate by lines and math.
        lines = max(1, text.count("\n") + 1)
        if "$$" in text:
            lines += 2 * text.count("$$")
        if "```plantuml" in text.lower():
            lines += 4
        base_h = grid.GetDefaultRowSize()
        w = max(120, min(420, grid.GetColSize(col)))
        h = min(220, max(base_h, 18 * lines + 8))
        return wx.Size(w, h)

