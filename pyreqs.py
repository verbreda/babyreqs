#!/usr/bin/env python3
"""pyreqs graphical requirements editor.

The GUI depends on wxPython; headless commands should use ``pyreqs_cli`` and
the ``pyreqs_core`` package instead.
"""

from __future__ import annotations

import csv
import hashlib
import os
import re
import sys
import zlib
from collections import OrderedDict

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
            + "\n\nInstall them with:\n"
            + "  pip install wxPython PyYAML\n"
        )
        raise SystemExit(1)

    import shutil

    if shutil.which("git") is None:
        sys.stderr.write("pyreqs requires git to be installed and available on PATH.\n")
        raise SystemExit(1)


_runtime_check()

import wx
import wx.grid as gridlib
import wx.html

from pyreqs_core import (
    BASE_COLUMNS,
    DEMO_SAMPLE_PARENT_LINKS,
    DEMO_SAMPLE_REQUIREMENTS,
    DEMO_SAMPLE_TITLE,
    DOCUMENTATION,
    STATUS_CHOICES,
    STATUS_COLOURS,
    RequirementWriteTransaction,
    _build_requirements_pdf,
    _build_write_plan,
    _initialize_repository,
    _is_git_repository,
    _load_requirement_rows,
    _load_title_metadata,
    _markdown_to_plain,
    _render_markdown_html,
    merge_title_metadata,
    _requirement_filename,
    _save_title_metadata,
    _status_colour_spec,
    _title_page_content,
    _validate_rows,
    _PdfDocument,
    plantuml_status,
)


HIERARCHY_FILTERS = ("Roots", "Leaves")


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


class DocumentationDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(
            parent,
            title="pyreqs Documentation",
            size=(860, 680),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.html_ctrl = wx.html.HtmlWindow(panel, style=wx.html.HW_SCROLLBAR_AUTO)
        self.html_ctrl.SetBorders(12)
        self.html_ctrl.SetPage(_render_markdown_html(DOCUMENTATION))
        self.html_ctrl.Bind(wx.html.EVT_HTML_LINK_CLICKED, self._on_link_clicked)
        sizer.Add(self.html_ctrl, 1, wx.EXPAND | wx.ALL, 10)
        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        button_sizer = self.CreateButtonSizer(wx.CLOSE)
        if button_sizer:
            outer_sizer.Add(button_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer_sizer)

        self.Bind(wx.EVT_BUTTON, self._on_close, id=wx.ID_CLOSE)
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.SetEscapeId(wx.ID_CLOSE)
        self.CentreOnParent()

    def _on_link_clicked(self, event):
        href = event.GetLinkInfo().GetHref()
        if href and wx.LaunchDefaultBrowser(href):
            return
        wx.MessageBox(f"Could not open link:\n{href}", "Link Error", wx.OK | wx.ICON_ERROR)

    def _on_close(self, event):
        if self.IsModal():
            self.EndModal(wx.ID_CLOSE)
        else:
            self.Destroy()


class MultiLineTextDialog(wx.Dialog):
    def __init__(self, parent, title: str, initial_text: str):
        super().__init__(
            parent,
            title=title,
            size=(520, 340),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.text_ctrl = wx.TextCtrl(
            panel,
            value=initial_text,
            style=wx.TE_MULTILINE | wx.TE_WORDWRAP | wx.TE_PROCESS_ENTER,
        )
        sizer.Add(self.text_ctrl, 1, wx.EXPAND | wx.ALL, 10)

        hint = wx.StaticText(
            panel,
            label=(
                "Tip: Markdown supported (bold, lists, tables, $math$, ```plantuml blocks). "
                "Ctrl+Enter to apply."
            ),
        )
        sizer.Add(hint, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        btn_sizer = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        if btn_sizer:
            outer_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer_sizer)

        self.text_ctrl.Bind(wx.EVT_KEY_DOWN, self._on_key_down)
        self.CentreOnParent()
        self.text_ctrl.SetFocus()
        self.text_ctrl.SetInsertionPointEnd()

    def _on_key_down(self, event):
        if event.ControlDown() and event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self.EndModal(wx.ID_OK)
        else:
            event.Skip()

    def get_text(self) -> str:
        return self.text_ctrl.GetValue()


class RelationEditorDialog(wx.Dialog):
    def __init__(
        self,
        parent,
        req_id: str,
        req_title: str,
        mode: str,
        candidates: list[tuple[str, str]],
        selected_codes: set[str],
    ):
        role_label = "Parent" if mode == "parents" else "Child"
        super().__init__(
            parent,
            title=f"Edit {role_label} Requirements for {req_id}",
            size=(540, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.candidates = candidates  # list of (req_id, title)
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        header = wx.StaticText(
            panel,
            label=f"{req_id}: {req_title or '(Untitled)'}\nSelect {role_label.lower()} requirements:",
        )
        sizer.Add(header, 0, wx.ALL, 10)

        choices = [f"{code} — {title}" if title else code for code, title in candidates]
        self.check_list = wx.CheckListBox(panel, choices=choices)
        for idx, (code, _) in enumerate(candidates):
            if code in selected_codes:
                self.check_list.Check(idx, True)

        sizer.Add(self.check_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(sizer)

        outer_sizer = wx.BoxSizer(wx.VERTICAL)
        outer_sizer.Add(panel, 1, wx.EXPAND)
        btn_sizer = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        if btn_sizer:
            outer_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer_sizer)

        self.CentreOnParent()

    def get_selected_codes(self) -> list[str]:
        result = []
        for idx, (code, _) in enumerate(self.candidates):
            if self.check_list.IsChecked(idx):
                result.append(code)
        return result


class SaveChangesDialog(wx.Dialog):
    """Preview the staged diff and choose a commit message."""

    def __init__(self, parent, diff: str, warnings: list[str], default_message: str):
        super().__init__(
            parent,
            title="Save and Commit Requirements",
            size=(820, 620),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        sizer.Add(wx.StaticText(panel, label="Commit message:"), 0, wx.ALL, 6)
        self.txt_message = wx.TextCtrl(panel, value=default_message)
        sizer.Add(self.txt_message, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        if warnings:
            warning_text = "Notes:\n" + "\n".join(f"  - {item}" for item in warnings)
            warning = wx.StaticText(panel, label=warning_text)
            warning.SetForegroundColour(wx.Colour(140, 29, 24))
            sizer.Add(warning, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        sizer.Add(wx.StaticText(panel, label="Changes to be committed:"), 0, wx.LEFT | wx.RIGHT, 6)
        self.txt_diff = wx.TextCtrl(
            panel,
            value=diff or "(no changes)",
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2 | wx.HSCROLL,
        )
        font = wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        self.txt_diff.SetFont(font)
        sizer.Add(self.txt_diff, 1, wx.EXPAND | wx.ALL, 6)

        panel.SetSizer(sizer)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(panel, 1, wx.EXPAND)
        buttons = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        if buttons:
            outer.Add(buttons, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer)
        self.txt_message.SetFocus()
        self.txt_message.SelectAll()
        self.CentreOnParent()

    def get_message(self) -> str:
        return self.txt_message.GetValue().strip()


class TitlePageDialog(wx.Dialog):
    """Edit the title and fields printed on the PDF title page."""

    def __init__(
        self,
        parent,
        title: str,
        subtitle: str,
        fields: list[tuple[str, str]],
    ):
        super().__init__(
            parent,
            title="Edit Title Page",
            size=(660, 540),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        heading = wx.FlexGridSizer(cols=2, hgap=8, vgap=6)
        heading.AddGrowableCol(1, 1)
        heading.Add(
            wx.StaticText(panel, label="Title:"),
            0,
            wx.ALIGN_CENTER_VERTICAL,
        )
        self.txt_title = wx.TextCtrl(panel, value=title)
        heading.Add(self.txt_title, 1, wx.EXPAND)
        heading.Add(
            wx.StaticText(panel, label="Subtitle:"),
            0,
            wx.ALIGN_CENTER_VERTICAL,
        )
        self.txt_subtitle = wx.TextCtrl(panel, value=subtitle)
        heading.Add(self.txt_subtitle, 1, wx.EXPAND)
        sizer.Add(heading, 0, wx.EXPAND | wx.ALL, 10)

        sizer.Add(
            wx.StaticText(panel, label="Additional fields:"),
            0,
            wx.LEFT | wx.RIGHT | wx.TOP,
            10,
        )

        self.grid = wx.grid.Grid(panel)
        row_count = max(len(fields), 1)
        self.grid.CreateGrid(row_count, 2)
        self.grid.SetColLabelValue(0, "Field")
        self.grid.SetColLabelValue(1, "Value")
        self.grid.SetColSize(0, 190)
        self.grid.SetColSize(1, 410)
        self.grid.SetRowLabelSize(0)
        for row, (label, value) in enumerate(fields):
            self.grid.SetCellValue(row, 0, label)
            self.grid.SetCellValue(row, 1, value)
        sizer.Add(self.grid, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        field_buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_add_field = wx.Button(panel, label="Add Field")
        self.btn_remove_field = wx.Button(panel, label="Remove Field")
        field_buttons.Add(self.btn_add_field, 0, wx.RIGHT, 6)
        field_buttons.Add(self.btn_remove_field, 0)
        sizer.Add(field_buttons, 0, wx.ALL, 10)

        hint = wx.StaticText(
            panel,
            label=(
                "Saved to title.yaml and committed. Use File > Generate PDF "
                "Document... to see the result."
            ),
        )
        hint.SetForegroundColour(wx.Colour(90, 90, 90))
        sizer.Add(hint, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(sizer)

        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(panel, 1, wx.EXPAND)
        buttons = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        if buttons:
            outer.Add(buttons, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer)

        self.Bind(wx.EVT_BUTTON, self._on_add_field, self.btn_add_field)
        self.Bind(wx.EVT_BUTTON, self._on_remove_field, self.btn_remove_field)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

        self.CentreOnParent()
        self.txt_title.SetFocus()

    def _on_add_field(self, event):
        row = self.grid.GetNumberRows()
        self.grid.AppendRows(1)
        self.grid.SetGridCursor(row, 0)
        self.grid.MakeCellVisible(row, 0)
        self.grid.SetFocus()
        self.grid.EnableCellEditControl()

    def _on_remove_field(self, event):
        row = self.grid.GetGridCursorRow()
        if row < 0:
            row = self.grid.GetNumberRows() - 1
        if row < 0:
            return
        if self.grid.GetNumberRows() > 1:
            self.grid.DeleteRows(row)
        else:
            self.grid.SetCellValue(row, 0, "")
            self.grid.SetCellValue(row, 1, "")

    def _validation_error(self) -> str:
        seen: set[str] = set()
        for row in range(self.grid.GetNumberRows()):
            label = self.grid.GetCellValue(row, 0).strip()
            value = self.grid.GetCellValue(row, 1).strip()
            if not label:
                if value:
                    return f"Field {row + 1} has a value but no name."
                continue
            key = label.lower()
            if key in seen:
                return f"Duplicate field name: {label}."
            seen.add(key)
        return ""

    def get_metadata(self) -> dict:
        metadata: dict = {}
        title = self.txt_title.GetValue().strip()
        subtitle = self.txt_subtitle.GetValue().strip()
        if title:
            metadata["title"] = title
        if subtitle:
            metadata["subtitle"] = subtitle
        fields: dict[str, str] = {}
        for row in range(self.grid.GetNumberRows()):
            label = self.grid.GetCellValue(row, 0).strip()
            value = self.grid.GetCellValue(row, 1).strip()
            if label and value:
                fields[label] = value
        if fields:
            metadata["fields"] = fields
        return metadata

    def _on_ok(self, event):
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()
        error = self._validation_error()
        if error:
            wx.MessageBox(error, "Title Page", wx.OK | wx.ICON_WARNING)
            return
        self.EndModal(wx.ID_OK)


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

            plain_fallback = _markdown_to_plain(display)
            text_colour = _readable_text_colour(bg)
            fg_hex = f"#{text_colour.GetRed():02X}{text_colour.GetGreen():02X}{text_colour.GetBlue():02X}"
            bg_hex = f"#{bg.GetRed():02X}{bg.GetGreen():02X}{bg.GetBlue():02X}"
            html_text = _render_markdown_html(display, fg_override=fg_hex)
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


class RequirementsEditor(wx.Frame):
    BASE_COLUMNS = ["id", "title", "reference", "status", "rationale", "notes"]
    VIRTUAL_COLUMNS = ["parents", "children"]
    TREE_SASH_WIDTH = 360

    def __init__(self, initial_repo_path: str | None = None):
        super().__init__(None, title="Requirements Markdown Editor", size=(1160, 620))

        self.repo_path: str | None = None

        # Each entry in self.rows is a dict:
        # {
        #   "rowid": str | None,
        #   "filename": str,
        #   "values": {col_name: str, ...},
        # }
        self.rows: list[dict] = []
        # Files that look like requirements but could not be loaded.  They are
        # preserved verbatim on save.
        self.protected_files: set[str] = set()
        # Directed edges: set of (child_code, parent_code)
        self.parent_links: set[tuple[str, str]] = set()
        self.filtered_indices: list[int] = []

        # Tree view state. A requirement can appear more than once when it has
        # multiple parents, so both directions are tracked.
        self.tree_item_to_data: dict[wx.TreeItemId, int] = {}
        self.data_to_tree_items: dict[int, list[wx.TreeItemId]] = {}
        self._suppress_tree_event: bool = False
        self._syncing_selection: bool = False
        self._tree_has_been_populated: bool = False
        self.tree_visible: bool = True
        self.tree_sash_pos: int = self.TREE_SASH_WIDTH
        # Status visibility filters used by the toolbar toggle buttons.
        self.status_visible: dict[str, bool] = {
            status: status not in ("Deleted", "Deferred")
            for status in STATUS_CHOICES
        }
        self.status_toggle_buttons: dict[str, wx.ToggleButton] = {}
        # Hierarchy filters used by the toolbar toggle buttons. Both off shows
        # every requirement; selecting Roots and/or Leaves narrows the view.
        self.hierarchy_visible: dict[str, bool] = {
            name: False for name in HIERARCHY_FILTERS
        }
        self.hierarchy_toggle_buttons: dict[str, wx.ToggleButton] = {}
        self.toolbar_action_ids: list[int] = []

        self.db_columns: list[str] = list(self.BASE_COLUMNS)
        self.custom_columns: list[str] = []
        self.display_columns: list[str] = list(self.BASE_COLUMNS) + list(self.VIRTUAL_COLUMNS)

        self.sort_col_idx: int | None = None
        self.sort_ascending: bool = True
        self.dirty: bool = False
        self._suppress_cell_event: bool = False
        self._md_cell_cache: OrderedDict[tuple[str, int, int, bool, bool], wx.Bitmap] = OrderedDict()

        self._init_ui()
        self._bind_shortcuts()
        self.Bind(wx.EVT_CLOSE, self.on_close)
        # Light theme only.
        self.Centre()

        if initial_repo_path:
            wx.CallAfter(self._open_repo, initial_repo_path)

    def _init_ui(self):
        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        self._build_menu_bar()
        self._build_toolbar()

        # Split view: requirement hierarchy tree on the left, grid on the right.
        self.splitter = wx.SplitterWindow(panel, style=wx.SP_LIVE_UPDATE)
        self.tree_panel = wx.Panel(self.splitter)
        self.grid_panel = wx.Panel(self.splitter)

        tree_sizer = wx.BoxSizer(wx.VERTICAL)
        tree_header = wx.StaticText(self.tree_panel, label="Requirement Hierarchy")
        tree_header.SetFont(
            wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        )
        tree_sizer.Add(tree_header, 0, wx.ALL, 8)

        self.tree = wx.TreeCtrl(
            self.tree_panel,
            style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT | wx.TR_FULL_ROW_HIGHLIGHT,
        )
        self.tree.AddRoot("All Requirements")
        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, self._on_tree_sel_changed)
        self.tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self._on_tree_item_activated)
        self.tree.Bind(wx.EVT_TREE_ITEM_MENU, self._on_tree_right_click)
        tree_sizer.Add(self.tree, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.tree_panel.SetSizer(tree_sizer)

        grid_sizer = wx.BoxSizer(wx.VERTICAL)
        self.grid = gridlib.Grid(self.grid_panel)
        self.grid.CreateGrid(0, 0)
        self.grid.EnableEditing(True)
        self.grid.SetRowLabelSize(42)
        self.grid.SetDefaultRowSize(34, resizeExistingRows=True)
        self.grid.SetDefaultCellAlignment(wx.ALIGN_LEFT, wx.ALIGN_TOP)
        self.grid.SetDefaultRenderer(gridlib.GridCellAutoWrapStringRenderer())
        self.grid.Bind(gridlib.EVT_GRID_CELL_CHANGED, self._on_cell_changed)
        self.grid.Bind(gridlib.EVT_GRID_LABEL_LEFT_CLICK, self._on_header_click)
        self.grid.Bind(gridlib.EVT_GRID_CELL_LEFT_DCLICK, self._on_cell_dclick)
        self.grid.Bind(gridlib.EVT_GRID_SELECT_CELL, self._on_grid_select_cell)
        self.grid.Bind(gridlib.EVT_GRID_CELL_RIGHT_CLICK, self._on_grid_right_click)
        self.grid.Bind(gridlib.EVT_GRID_LABEL_RIGHT_CLICK, self._on_grid_label_right_click)
        self.grid.Bind(wx.EVT_SIZE, self._on_grid_resize)
        grid_sizer.Add(self.grid, 1, wx.EXPAND)
        self.grid_panel.SetSizer(grid_sizer)

        self.splitter.SplitVertically(self.tree_panel, self.grid_panel, self.TREE_SASH_WIDTH)
        self.splitter.SetMinimumPaneSize(240)
        self.splitter.SetSashGravity(0.0)
        self.splitter.Bind(wx.EVT_SPLITTER_SASH_POS_CHANGED, self._on_tree_sash_changed)
        main_sizer.Add(self.splitter, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        panel.SetSizer(main_sizer)

        # Two-pane Summary Status Bar
        self.CreateStatusBar(2)
        self.SetStatusWidths([180, -1])
        self.SetStatusText("No repository loaded", 0)

        self._set_controls_enabled(False)

    def _build_menu_bar(self):
        menu_bar = wx.MenuBar()
        self.id_show_in_grid = wx.NewIdRef()

        file_menu = wx.Menu()
        self.mi_open = file_menu.Append(wx.ID_ANY, "Open Repository...\tCtrl+O")
        self.mi_new_empty = file_menu.Append(wx.ID_ANY, "Create New Repository...\tCtrl+N")
        self.mi_create_sample = file_menu.Append(wx.ID_ANY, "Create Demo Requirements Repository...")
        file_menu.AppendSeparator()
        self.mi_import_csv = file_menu.Append(wx.ID_ANY, "Import CSV...\tCtrl+I")
        self.mi_export_csv = file_menu.Append(wx.ID_ANY, "Export CSV...\tCtrl+Shift+E")
        self.mi_generate_pdf = file_menu.Append(wx.ID_ANY, "Generate PDF Document...")
        self.mi_edit_title_page = file_menu.Append(wx.ID_ANY, "Edit Title Page...")
        file_menu.AppendSeparator()
        self.mi_save = file_menu.Append(wx.ID_ANY, "Save and Commit\tCtrl+S")
        menu_bar.Append(file_menu, "&File")

        edit_menu = wx.Menu()
        self.mi_add_row = edit_menu.Append(wx.ID_ANY, "Add Row\tInsert")
        self.mi_dup_row = edit_menu.Append(wx.ID_ANY, "Duplicate Row\tCtrl+Shift+D")
        self.mi_delete_row = edit_menu.Append(wx.ID_ANY, "Delete Selected\tCtrl+D")
        edit_menu.AppendSeparator()
        self.mi_edit_text = edit_menu.Append(wx.ID_ANY, "Edit Text...\tCtrl+E")
        self.mi_edit_parents = edit_menu.Append(wx.ID_ANY, "Edit Parents...\tCtrl+P")
        self.mi_edit_children = edit_menu.Append(wx.ID_ANY, "Edit Children...\tCtrl+Shift+P")
        edit_menu.AppendSeparator()
        self.mi_add_column = edit_menu.Append(wx.ID_ANY, "Add Custom Column...")
        self.mi_remove_column = edit_menu.Append(wx.ID_ANY, "Remove Custom Column...")
        edit_menu.AppendSeparator()
        self.mi_reload = edit_menu.Append(wx.ID_ANY, "Discard / Reload\tCtrl+R")
        menu_bar.Append(edit_menu, "&Edit")

        view_menu = wx.Menu()
        self.mi_toggle_tree = view_menu.Append(
            wx.ID_ANY, "Show Tree\tCtrl+T", kind=wx.ITEM_CHECK
        )
        self.mi_expand_tree = view_menu.Append(wx.ID_ANY, "Expand Tree")
        self.mi_collapse_tree = view_menu.Append(wx.ID_ANY, "Collapse Tree")
        menu_bar.Append(view_menu, "&View")

        help_menu = wx.Menu()
        self.mi_documentation = help_menu.Append(wx.ID_ANY, "Documentation...\tF1")
        self.mi_plantuml_status = help_menu.Append(wx.ID_ANY, "PlantUML Renderer Status...")
        menu_bar.Append(help_menu, "&Help")

        self.SetMenuBar(menu_bar)
        self.mi_toggle_tree.Check(self.tree_visible)

        bindings = (
            (self.mi_open, self.on_open_repository),
            (self.mi_new_empty, self.on_create_empty_repository),
            (self.mi_create_sample, self.on_create_sample_repository),
            (self.mi_import_csv, self.on_import_csv),
            (self.mi_export_csv, self.on_export_csv),
            (self.mi_generate_pdf, self.on_generate_pdf),
            (self.mi_edit_title_page, self.on_edit_title_page),
            (self.mi_save, self.on_save_changes),
            (self.mi_add_row, self.on_add_row),
            (self.mi_dup_row, self.on_duplicate_row),
            (self.mi_delete_row, self.on_delete_row),
            (self.mi_edit_text, self.on_edit_text),
            (self.mi_add_column, self.on_add_custom_column),
            (self.mi_remove_column, self.on_remove_custom_column),
            (self.mi_reload, self.on_reload),
            (self.mi_toggle_tree, self.on_toggle_tree),
            (self.mi_expand_tree, self.on_expand_tree),
            (self.mi_collapse_tree, self.on_collapse_tree),
            (self.mi_documentation, self.on_show_documentation),
            (self.mi_plantuml_status, self.on_plantuml_status),
        )
        for item, handler in bindings:
            self.Bind(wx.EVT_MENU, handler, id=item.GetId())
        self.Bind(
            wx.EVT_MENU,
            lambda evt: self.on_edit_relations("parents"),
            id=self.mi_edit_parents.GetId(),
        )
        self.Bind(
            wx.EVT_MENU,
            lambda evt: self.on_edit_relations("children"),
            id=self.mi_edit_children.GetId(),
        )
        self.Bind(wx.EVT_MENU, self._on_show_in_grid, id=self.id_show_in_grid.GetId())

        self.repo_action_menu_items = (
            self.mi_import_csv,
            self.mi_export_csv,
            self.mi_generate_pdf,
            self.mi_edit_title_page,
            self.mi_save,
            self.mi_add_row,
            self.mi_dup_row,
            self.mi_delete_row,
            self.mi_edit_text,
            self.mi_edit_parents,
            self.mi_edit_children,
            self.mi_add_column,
            self.mi_remove_column,
            self.mi_reload,
        )

    def _build_toolbar(self):
        self.toolbar = wx.ToolBar(self, style=wx.TB_HORIZONTAL | wx.TB_FLAT)
        self.toolbar.SetToolBitmapSize(wx.Size(16, 16))

        def bitmap(art_id):
            return wx.ArtProvider.GetBitmap(art_id, wx.ART_TOOLBAR, wx.Size(16, 16))

        def add_action(art_id, label, help_text, handler, requires_repo=True):
            tool = self.toolbar.AddTool(
                wx.ID_ANY, label, bitmap(art_id), shortHelp=help_text
            )
            self.Bind(wx.EVT_TOOL, handler, id=tool.GetId())
            if requires_repo:
                self.toolbar_action_ids.append(tool.GetId())
            return tool

        def add_check(art_id, label, help_text, checked):
            tool = self.toolbar.AddCheckTool(
                wx.ID_ANY, label, bitmap(art_id), shortHelp=help_text
            )
            self.toolbar.ToggleTool(tool.GetId(), bool(checked))
            return tool

        # Edit commands.
        add_action(
            wx.ART_PLUS,
            "Add Row",
            "Add a new requirement row",
            self.on_add_row,
        )
        add_action(
            wx.ART_COPY,
            "Duplicate Row",
            "Duplicate the selected requirement",
            self.on_duplicate_row,
        )
        add_action(
            wx.ART_DELETE,
            "Delete Selected",
            "Mark the selected requirement deleted",
            self.on_delete_row,
        )
        add_action(
            wx.ART_EDIT,
            "Edit Text",
            "Edit the selected requirement text",
            self.on_edit_text,
        )
        add_action(
            wx.ART_GO_TO_PARENT,
            "Edit Parents",
            "Edit the selected requirement's parents",
            lambda evt: self.on_edit_relations("parents"),
        )
        add_action(
            wx.ART_GO_DOWN,
            "Edit Children",
            "Edit the selected requirement's children",
            lambda evt: self.on_edit_relations("children"),
        )
        self.toolbar.AddSeparator()

        # View commands.
        self.tool_toggle_tree = add_check(
            wx.ART_LIST_VIEW,
            "Show Tree",
            "Show or hide the requirement tree",
            self.tree_visible,
        )
        self.Bind(wx.EVT_TOOL, self.on_toggle_tree, id=self.tool_toggle_tree.GetId())
        add_action(
            wx.ART_GO_FORWARD,
            "Expand Tree",
            "Expand all tree nodes",
            self.on_expand_tree,
            requires_repo=False,
        )
        add_action(
            wx.ART_GO_BACK,
            "Collapse Tree",
            "Collapse all tree nodes",
            self.on_collapse_tree,
            requires_repo=False,
        )

        # Status filters. Deleted and Deferred start hidden.
        self.toolbar.AddSeparator()
        status_label = wx.StaticText(self.toolbar, label="Status:")
        status_label.SetToolTip("Show or hide requirements by status")
        self.toolbar.AddControl(status_label)
        for status in STATUS_CHOICES:
            button = wx.ToggleButton(self.toolbar, label=status)
            button.SetValue(self.status_visible[status])
            button.SetToolTip(f"Show requirements with status: {status}")
            button.Bind(
                wx.EVT_TOGGLEBUTTON,
                lambda evt, name=status: self._on_status_toggle(
                    name, bool(evt.GetEventObject().GetValue())
                ),
            )
            self.toolbar.AddControl(button)
            self.status_toggle_buttons[status] = button

        # Hierarchy filters. Roots/Leaves are selectors; use either or both to
        # restrict the view to top-level and/or childless requirements.
        self.toolbar.AddSeparator()
        hierarchy_label = wx.StaticText(self.toolbar, label="Hierarchy:")
        hierarchy_label.SetToolTip("Show only roots and/or leaves")
        self.toolbar.AddControl(hierarchy_label)
        for name in HIERARCHY_FILTERS:
            button = wx.ToggleButton(self.toolbar, label=name)
            button.SetValue(self.hierarchy_visible[name])
            description = "no parents" if name == "Roots" else "no children"
            button.SetToolTip(f"Show only requirements with {description}")
            button.Bind(
                wx.EVT_TOGGLEBUTTON,
                lambda evt, kind=name: self._on_hierarchy_toggle(
                    kind, bool(evt.GetEventObject().GetValue())
                ),
            )
            self.toolbar.AddControl(button)
            self.hierarchy_toggle_buttons[name] = button

        # Filter controls sit to the right of the status toggles.
        self.toolbar.AddSeparator()
        add_action(
            wx.ART_CROSS_MARK,
            "Clear Filter",
            "Clear the current filter",
            self._on_clear_filter,
        )

        self._filter_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_filter_timer, self._filter_timer)

        self.txt_search = wx.TextCtrl(self.toolbar, size=(190, -1))
        self.txt_search.SetHint("Filter requirements...")
        self.txt_search.SetToolTip("Filter requirements")
        self.txt_search.Bind(wx.EVT_TEXT, self._on_filter_changed)
        self.toolbar.AddControl(self.txt_search)

        self.choice_filter_col = wx.Choice(
            self.toolbar, choices=["All Columns"], size=(140, -1)
        )
        self.choice_filter_col.SetSelection(0)
        self.choice_filter_col.SetToolTip("Filter by column")
        self.choice_filter_col.Bind(
            wx.EVT_CHOICE, lambda evt: self._refresh_grid_view()
        )
        self.toolbar.AddControl(self.choice_filter_col)

        self.toolbar.Realize()
        self.SetToolBar(self.toolbar)

    def _bind_shortcuts(self):
        id_esc = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self._on_escape, id=id_esc)
        accel_entries = [(wx.ACCEL_NORMAL, wx.WXK_ESCAPE, id_esc)]
        if getattr(self, "mi_reload", None):
            accel_entries.append((wx.ACCEL_NORMAL, wx.WXK_F5, self.mi_reload.GetId()))
        if getattr(self, "mi_documentation", None):
            accel_entries.append((wx.ACCEL_NORMAL, wx.WXK_F1, self.mi_documentation.GetId()))
        self.SetAcceleratorTable(wx.AcceleratorTable(accel_entries))

    def _set_controls_enabled(self, enabled: bool):
        for ctrl in (self.txt_search, self.choice_filter_col):
            ctrl.Enable(enabled)
        for item in self.repo_action_menu_items:
            item.Enable(enabled)
        for tool_id in self.toolbar_action_ids:
            self.toolbar.EnableTool(tool_id, enabled)
        for button in self.status_toggle_buttons.values():
            button.Enable(enabled)
        for button in self.hierarchy_toggle_buttons.values():
            button.Enable(enabled)

    # ------------------------------------------------------------------
    # Context menus
    # ------------------------------------------------------------------

    def _show_popup_menu(self, window, position, entries):
        """entries are (command_id, label, enabled) tuples or None for a separator."""
        menu = wx.Menu()
        try:
            for entry in entries:
                if entry is None:
                    menu.AppendSeparator()
                    continue
                menu_id, label, enabled = entry
                item = wx.MenuItem(menu, menu_id, label)
                menu.Append(item)
                item.Enable(enabled)
            window.PopupMenu(menu, position)
        finally:
            menu.Destroy()

    def _show_grid_context_menu(self, position):
        enabled = self.repo_path is not None
        entries = (
            (self.mi_edit_text.GetId(), "Edit Text...", enabled),
            (self.mi_edit_parents.GetId(), "Edit Parents...", enabled),
            (self.mi_edit_children.GetId(), "Edit Children...", enabled),
            None,
            (self.mi_dup_row.GetId(), "Duplicate Row", enabled),
            (self.mi_delete_row.GetId(), "Delete Selected", enabled),
            None,
            (self.mi_save.GetId(), "Save Changes", enabled),
        )
        self._show_popup_menu(self.grid, position, entries)

    def _show_tree_context_menu(self, position):
        enabled = self.repo_path is not None
        entries = (
            (self.id_show_in_grid.GetId(), "Show in Grid", enabled),
            None,
            (self.mi_edit_text.GetId(), "Edit Text...", enabled),
            (self.mi_edit_parents.GetId(), "Edit Parents...", enabled),
            (self.mi_edit_children.GetId(), "Edit Children...", enabled),
            None,
            (self.mi_dup_row.GetId(), "Duplicate Requirement", enabled),
            (self.mi_delete_row.GetId(), "Delete Requirement", enabled),
            None,
            (self.mi_expand_tree.GetId(), "Expand Tree", True),
            (self.mi_collapse_tree.GetId(), "Collapse Tree", True),
        )
        self._show_popup_menu(self.tree, position, entries)

    def _prepare_grid_context(self, row: int, col: int) -> bool:
        if not 0 <= row < len(self.filtered_indices):
            return False
        self._syncing_selection = True
        try:
            last_col = max(self.grid.GetNumberCols() - 1, 0)
            cursor_col = col if 0 <= col <= last_col else 0
            self.grid.SelectBlock(row, 0, row, last_col, False)
            self.grid.SetGridCursor(row, cursor_col)
            self._select_tree_item(self.filtered_indices[row])
        finally:
            self._syncing_selection = False
        return True

    def _on_grid_right_click(self, event):
        if self._prepare_grid_context(event.GetRow(), event.GetCol()):
            self._show_grid_context_menu(event.GetPosition())
        else:
            event.Skip()

    def _on_grid_label_right_click(self, event):
        # Row headers get the row menu; column headers keep default behaviour.
        if self._prepare_grid_context(event.GetRow(), 0):
            self._show_grid_context_menu(event.GetPosition())
        else:
            event.Skip()

    def _on_tree_right_click(self, event):
        data_idx = self.tree_item_to_data.get(event.GetItem())
        if data_idx is not None:
            self._syncing_selection = True
            try:
                self._select_grid_row(data_idx)
            finally:
                self._syncing_selection = False
        self._show_tree_context_menu(event.GetPoint())

    def _on_show_in_grid(self, event):
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return
        self._select_grid_row(data_idx)
        self.grid.SetFocus()
        self._update_status_bar()

    def _set_dirty(self, dirty: bool):
        self.dirty = dirty
        if self.repo_path:
            star = " *" if dirty else ""
            self.SetTitle(f"Requirements Markdown Editor - {self.repo_path}{star}")
        else:
            self.SetTitle("Requirements Markdown Editor")

    def _confirm_discard_changes(self) -> bool:
        if not self.dirty:
            return True
        dlg = wx.MessageDialog(
            self,
            "You have unsaved changes. Would you like to save them before continuing?",
            "Unsaved Changes",
            wx.YES_NO | wx.CANCEL | wx.ICON_WARNING,
        )
        dlg.SetYesNoCancelLabels("Save", "Discard", "Cancel")
        res = dlg.ShowModal()
        dlg.Destroy()
        if res == wx.ID_YES:
            return self.save_changes()
        if res == wx.ID_NO:
            return True
        return False

    def on_open_repository(self, event):
        if not self._confirm_discard_changes():
            return
        default_dir = self.repo_path or os.getcwd()
        with wx.DirDialog(
            self,
            "Open Requirements Repository",
            defaultPath=default_dir,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath().strip()
        if path:
            self._open_repo(path)

    def on_create_empty_repository(self, event):
        if not self._confirm_discard_changes():
            return
        parent_dir = os.path.dirname(self.repo_path) if self.repo_path else os.getcwd()
        with wx.DirDialog(
            self,
            "Select Parent Directory for New Repository",
            defaultPath=parent_dir,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            parent_dir = dlg.GetPath()
        with wx.TextEntryDialog(
            self,
            "Repository directory name:",
            "New Requirements Repository",
            "requirements",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = dlg.GetValue().strip()
        if not name:
            return
        path = os.path.join(parent_dir, name)
        if os.path.exists(path):
            wx.MessageBox(
                f"The directory already exists:\n{path}",
                "Create Error",
                wx.OK | wx.ICON_ERROR,
            )
            return
        if not self._initialize_repository(path):
            return
        self._open_repo(path)

    def on_create_sample_repository(self, event):
        if not self._confirm_discard_changes():
            return
        parent_dir = os.path.dirname(self.repo_path) if self.repo_path else os.getcwd()
        with wx.DirDialog(
            self,
            "Select Parent Directory for Sample Repository",
            defaultPath=parent_dir,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            parent_dir = dlg.GetPath()
        with wx.TextEntryDialog(
            self,
            "Repository directory name:",
            "Demo Requirements Repository",
            "pyreqs_demo_sample",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = dlg.GetValue().strip()
        if not name:
            return

        path = os.path.join(parent_dir, name)
        if os.path.exists(path):
            wx.MessageBox(
                f"The directory already exists:\n{path}",
                "Create Error",
                wx.OK | wx.ICON_ERROR,
            )
            return
        if not self._initialize_repository(path, title_metadata=DEMO_SAMPLE_TITLE):
            return

        rows = []
        for row_number, sample in enumerate(DEMO_SAMPLE_REQUIREMENTS, start=1):
            values = {col: "" for col in self.BASE_COLUMNS}
            values.update(
                {
                    "id": sample["id"],
                    "title": sample["title"],
                    "reference": sample["reference"],
                    "status": sample["status"],
                    "rationale": sample["rationale"],
                    "notes": sample["notes"],
                    "owner": sample["owner"],
                    "priority": sample["priority"],
                    "verification": sample["verification"],
                }
            )
            rows.append(
                {
                    "rowid": str(row_number),
                    "filename": _requirement_filename(sample["id"]),
                    "values": values,
                }
            )
        self.repo_path = path
        self.parent_links = set(DEMO_SAMPLE_PARENT_LINKS)
        self.rows = rows
        self.custom_columns = ["owner", "priority", "verification"]
        self._refresh_column_model()
        self._set_dirty(True)
        if not self.save_changes(interactive=False):
            self.repo_path = None
            self.rows = []
            self.parent_links = set()
            self._set_dirty(False)
            return
        self._open_repo(path)

    def _initialize_repository(
        self, path: str, title_metadata: dict | None = None
    ) -> bool:
        try:
            result = _initialize_repository(path, title_metadata=title_metadata)
        except OSError as exc:
            wx.MessageBox(f"Failed to create repository:\n{exc}", "Create Error", wx.OK | wx.ICON_ERROR)
            return False
        if not result.ok:
            wx.MessageBox(
                f"Failed to initialize git repository:\n{result.message}",
                "Create Error",
                wx.OK | wx.ICON_ERROR,
            )
            return False
        return True

    def _open_repo(self, path: str) -> bool:
        path = os.path.abspath(path)
        if not _is_git_repository(path):
            wx.MessageBox(
                f"The directory is not a git repository:\n{path}",
                "Open Error",
                wx.OK | wx.ICON_ERROR,
            )
            return False

        self.repo_path = path
        self.sort_col_idx = None
        self.sort_ascending = True
        self._tree_has_been_populated = False
        self._reset_filters()
        self._set_controls_enabled(True)
        self.load_requirements()
        return True

    def load_requirements(self, show_warnings: bool = True):
        if not self.repo_path:
            return

        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        result = _load_requirement_rows(self.repo_path)
        self.rows = result.rows
        self.parent_links = result.parent_links
        self.protected_files = set(result.protected_files)
        self.custom_columns = list(result.custom_columns)
        self.db_columns = list(self.BASE_COLUMNS) + self.custom_columns
        self.display_columns = list(self.db_columns) + list(self.VIRTUAL_COLUMNS)

        prev_choice = self.choice_filter_col.GetStringSelection()
        filter_items = ["All Columns"] + self.display_columns
        self.choice_filter_col.Clear()
        self.choice_filter_col.AppendItems(filter_items)
        if prev_choice in filter_items:
            self.choice_filter_col.SetStringSelection(prev_choice)
        else:
            self.choice_filter_col.SetSelection(0)

        self._set_dirty(False)
        self._refresh_grid_view()

        warnings = list(result.warnings)
        if warnings and show_warnings:
            wx.MessageBox(
                "Notes while loading requirements:\n\n" + "\n".join(warnings),
                "Load Warnings",
                wx.OK | wx.ICON_WARNING,
            )

    def on_plantuml_status(self, event):
        wx.MessageBox(plantuml_status(), "PlantUML Renderer", wx.OK | wx.ICON_INFORMATION)

    def _get_parents_for(self, req_id: str) -> list[str]:
        if not req_id:
            return []
        return sorted([p for (c, p) in self.parent_links if c == req_id])

    def _get_children_for(self, req_id: str) -> list[str]:
        if not req_id:
            return []
        return sorted([c for (c, p) in self.parent_links if p == req_id])

    def _get_cell_display_value(self, row_dict: dict, col_name: str) -> str:
        req_id = row_dict["values"].get("id", "").strip()
        if col_name == "parents":
            return "\n".join(self._get_parents_for(req_id))
        if col_name == "children":
            return "\n".join(self._get_children_for(req_id))
        return row_dict["values"].get(col_name, "")

    def _is_custom_column(self, col_name: str) -> bool:
        return col_name in self.custom_columns

    @staticmethod
    def _normalize_column_name(name: str) -> str:
        cleaned = re.sub(r"[^A-Za-z0-9_ -]+", "", name.strip())
        cleaned = re.sub(r"\s+", "_", cleaned)
        cleaned = re.sub(r"_+", "_", cleaned).strip("_")
        return cleaned

    def _refresh_column_model(self):
        self.db_columns = list(self.BASE_COLUMNS) + self.custom_columns
        self.display_columns = list(self.db_columns) + list(self.VIRTUAL_COLUMNS)
        for row in self.rows:
            for col in self.custom_columns:
                row["values"].setdefault(col, "")

    def _status_key(self, row_dict: dict) -> str:
        """Return the canonical status for a row, treating blanks as Draft."""
        status = row_dict["values"].get("status", "").strip()
        if not status:
            return "Draft"
        for choice in STATUS_CHOICES:
            if status.lower() == choice.lower():
                return choice
        return status

    def _is_row_status_visible(self, row_dict: dict) -> bool:
        return self.status_visible.get(self._status_key(row_dict), True)

    def _set_status_visible(self, status: str, visible: bool):
        if status not in self.status_visible:
            return
        visible = bool(visible)
        self.status_visible[status] = visible

        button = self.status_toggle_buttons.get(status)
        if button is not None and bool(button.GetValue()) != visible:
            button.SetValue(visible)

        self._refresh_grid_view()

    def _on_status_toggle(self, status: str, visible: bool):
        self._set_status_visible(status, visible)

    def _set_hierarchy_visible(self, name: str, visible: bool, refresh: bool = True):
        if name not in self.hierarchy_visible:
            return
        visible = bool(visible)
        self.hierarchy_visible[name] = visible

        button = self.hierarchy_toggle_buttons.get(name)
        if button is not None and bool(button.GetValue()) != visible:
            button.SetValue(visible)

        if refresh:
            self._refresh_grid_view()

    def _on_hierarchy_toggle(self, name: str, visible: bool):
        self._set_hierarchy_visible(name, visible)

    def _clear_hierarchy_filters(self, refresh: bool = True):
        for name in HIERARCHY_FILTERS:
            self._set_hierarchy_visible(name, False, refresh=False)
        if refresh:
            self._refresh_grid_view()

    def _reset_filters(self):
        """Restore the default filters, e.g. when another repository is opened."""
        self._filter_timer.Stop()
        self.txt_search.ChangeValue("")
        self.choice_filter_col.SetSelection(0)
        self._clear_hierarchy_filters(refresh=False)
        for status in STATUS_CHOICES:
            visible = status not in ("Deleted", "Deferred")
            self.status_visible[status] = visible
            button = self.status_toggle_buttons.get(status)
            if button is not None and bool(button.GetValue()) != visible:
                button.SetValue(visible)

    def _reveal_requirement(self, data_idx: int):
        """Make a newly added row visible, clearing filters only if necessary."""
        if data_idx not in self.filtered_indices:
            if not self._is_row_status_visible(self.rows[data_idx]):
                self._set_status_visible(self._status_key(self.rows[data_idx]), True)
            if data_idx not in self.filtered_indices and any(
                self.hierarchy_visible.values()
            ):
                self._clear_hierarchy_filters()
            if data_idx not in self.filtered_indices:
                self._filter_timer.Stop()
                self.txt_search.ChangeValue("")
                self.choice_filter_col.SetSelection(0)
                self._refresh_grid_view()

        if data_idx not in self.filtered_indices:
            return
        grid_r = self.filtered_indices.index(data_idx)
        title_col = (
            self.display_columns.index("title")
            if "title" in self.display_columns
            else min(1, max(self.grid.GetNumberCols() - 1, 0))
        )
        self.grid.MakeCellVisible(grid_r, title_col)
        self.grid.SetGridCursor(grid_r, title_col)

    def _sort_key(self, val: str):
        if val == "":
            return (2, 0, "")
        try:
            return (0, float(val), "")
        except ValueError:
            return (1, 0, val.lower())

    def _refresh_grid_view(self):
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        previous_idx = self._get_selected_data_index()
        previous_col = self.grid.GetGridCursorCol() if self.grid.GetNumberRows() else -1
        previous_selection = self.grid.GetSelectedRows()
        previous_view = self.grid.GetViewStart()

        self._md_cell_cache.clear()
        search_term = self.txt_search.GetValue().strip().lower()
        filter_col = self.choice_filter_col.GetStringSelection()
        show_roots = self.hierarchy_visible.get("Roots", False)
        show_leaves = self.hierarchy_visible.get("Leaves", False)
        hierarchy_filter = show_roots or show_leaves

        # Filter indices
        indices = []
        for idx in range(len(self.rows)):
            row_dict = self.rows[idx]
            if not self._is_row_status_visible(row_dict):
                continue
            if hierarchy_filter:
                req_id = row_dict["values"].get("id", "").strip()
                is_root = not self._get_parents_for(req_id)
                is_leaf = not self._get_children_for(req_id)
                if not ((show_roots and is_root) or (show_leaves and is_leaf)):
                    continue
            if not search_term:
                indices.append(idx)
                continue
            if filter_col and filter_col != "All Columns":
                val = self._get_cell_display_value(row_dict, filter_col).lower()
                if search_term in val:
                    indices.append(idx)
            else:
                if any(
                    search_term in self._get_cell_display_value(row_dict, c).lower()
                    for c in self.display_columns
                ):
                    indices.append(idx)

        # Sort indices
        if self.sort_col_idx is not None and 0 <= self.sort_col_idx < len(self.display_columns):
            sort_col_name = self.display_columns[self.sort_col_idx]
            indices.sort(
                key=lambda i: self._sort_key(self._get_cell_display_value(self.rows[i], sort_col_name)),
                reverse=not self.sort_ascending,
            )

        self.filtered_indices = indices

        self._suppress_cell_event = True
        self.grid.BeginBatch()
        try:
            if self.grid.GetNumberRows() > 0:
                self.grid.DeleteRows(0, self.grid.GetNumberRows())
            if self.grid.GetNumberCols() > 0:
                self.grid.DeleteCols(0, self.grid.GetNumberCols())

            self.grid.AppendCols(len(self.display_columns))
            for c_idx, col_name in enumerate(self.display_columns):
                label = "Parents" if col_name == "parents" else ("Children" if col_name == "children" else col_name)
                if self.sort_col_idx == c_idx:
                    label += " ▲" if self.sort_ascending else " ▼"
                self.grid.SetColLabelValue(c_idx, label)

            if self.filtered_indices:
                self.grid.AppendRows(len(self.filtered_indices))
                for grid_r, data_idx in enumerate(self.filtered_indices):
                    row_dict = self.rows[data_idx]
                    for c_idx, col_name in enumerate(self.display_columns):
                        val = self._get_cell_display_value(row_dict, col_name)
                        status = row_dict["values"].get("status", "").strip()
                        self.grid.SetCellValue(grid_r, c_idx, val)
                        self._style_cell(grid_r, c_idx, col_name, val, status)

            self._auto_stretch_columns()
            if previous_idx is not None and previous_idx in self.filtered_indices:
                grid_r = self.filtered_indices.index(previous_idx)
                col = previous_col
                if col < 0 or col >= len(self.display_columns):
                    col = 0
                self.grid.SetGridCursor(grid_r, col)
                if previous_selection:
                    self.grid.SelectRow(grid_r, True)
                self.grid.MakeCellVisible(grid_r, col)
            self.grid.Scroll(*previous_view)
        finally:
            self.grid.EndBatch()
            self._suppress_cell_event = False

        self._refresh_tree_view()
        self._update_status_bar()

    # ------------------------------------------------------------------
    # Hierarchy tree
    # ------------------------------------------------------------------

    def _iter_tree_items(self):
        """Yield all real (non-root) items currently in the tree."""
        root = self.tree.GetRootItem()
        if not root.IsOk():
            return
        stack = []
        item, cookie = self.tree.GetFirstChild(root)
        while item.IsOk():
            stack.append(item)
            item, cookie = self.tree.GetNextChild(root, cookie)
        while stack:
            item = stack.pop()
            yield item
            child, child_cookie = self.tree.GetFirstChild(item)
            while child.IsOk():
                stack.append(child)
                child, child_cookie = self.tree.GetNextChild(item, child_cookie)

    def _capture_tree_state(self) -> tuple[set[str], str | None]:
        expanded_codes: set[str] = set()
        for item in self._iter_tree_items():
            if not item.IsOk() or not self.tree.IsExpanded(item):
                continue
            data_idx = self.tree_item_to_data.get(item)
            if data_idx is None or data_idx >= len(self.rows):
                continue
            req_id = self.rows[data_idx]["values"].get("id", "").strip()
            if req_id:
                expanded_codes.add(req_id)

        selected_code = None
        selected_item = self.tree.GetSelection()
        if selected_item.IsOk():
            data_idx = self.tree_item_to_data.get(selected_item)
            if data_idx is not None and data_idx < len(self.rows):
                selected_code = self.rows[data_idx]["values"].get("id", "").strip() or None
        return expanded_codes, selected_code

    @staticmethod
    def _tree_sort_key(code: str):
        return (code.lower(), code)

    def _tree_label(self, data_idx: int) -> str:
        vals = self.rows[data_idx]["values"]

        def clean(key: str, fallback: str) -> str:
            # Collapse embedded whitespace/newlines so a multi-line title or
            # stray double spaces don't add gaps inside the tree label.
            text = " ".join(str(vals.get(key, "")).split())
            return text or fallback

        req_id = clean("id", "(no id)")
        title = clean("title", "(Untitled)")
        status = clean("status", "Draft")
        return f"{req_id} — {title} [{status}]"

    def _refresh_tree_view(self):
        """Rebuild the parent/child hierarchy from the in-memory rows."""
        if not hasattr(self, "tree"):
            return

        previous_suppression = self._suppress_tree_event
        self._suppress_tree_event = True
        try:
            expanded_codes, selected_code = self._capture_tree_state()
            first_build = not self._tree_has_been_populated

            self.tree.DeleteAllItems()
            self.tree_item_to_data.clear()
            self.data_to_tree_items.clear()
            root = self.tree.AddRoot("All Requirements")

            code_to_index: dict[str, int] = {}
            for idx, row in enumerate(self.rows):
                if not self._is_row_status_visible(row):
                    continue
                req_id = row["values"].get("id", "").strip()
                if req_id:
                    code_to_index.setdefault(req_id, idx)

            children_map: dict[str, list[str]] = {code: [] for code in code_to_index}
            has_parent: set[str] = set()
            for child_code, parent_code in self.parent_links:
                if child_code in code_to_index and parent_code in code_to_index:
                    children_map[parent_code].append(child_code)
                    has_parent.add(child_code)
            for code in children_map:
                children_map[code] = sorted(set(children_map[code]), key=self._tree_sort_key)

            covered: set[str] = set()

            def add_node(parent_item, code: str, path: set[str]):
                # Guard against cycles in repositories edited outside this app.
                if code in path:
                    return
                data_idx = code_to_index[code]
                item = self.tree.AppendItem(parent_item, self._tree_label(data_idx))
                self.tree_item_to_data[item] = data_idx
                self.data_to_tree_items.setdefault(data_idx, []).append(item)

                status = self.rows[data_idx]["values"].get("status", "").strip()
                colour_spec = _status_colour_spec(status)
                self.tree.SetItemTextColour(item, _as_wx_colour(colour_spec["tree"]))
                if status.lower() == "active":
                    self.tree.SetItemBold(item, True)

                for child_code in children_map.get(code, []):
                    add_node(item, child_code, path | {code})
                covered.add(code)

            for code in sorted(code_to_index, key=self._tree_sort_key):
                if code not in has_parent:
                    add_node(root, code, set())
            # Anything left is part of a cycle or references only missing parents.
            for code in sorted(code_to_index, key=self._tree_sort_key):
                if code not in covered:
                    add_node(root, code, set())

            top_level_items = []
            item, cookie = self.tree.GetFirstChild(root)
            while item.IsOk():
                top_level_items.append(item)
                item, cookie = self.tree.GetNextChild(root, cookie)

            if first_build:
                for item in top_level_items:
                    self.tree.Expand(item)
                self._tree_has_been_populated = True
            else:
                for data_idx, items in self.data_to_tree_items.items():
                    req_id = self.rows[data_idx]["values"].get("id", "").strip()
                    if req_id in expanded_codes:
                        for item in items:
                            if item.IsOk():
                                self.tree.Expand(item)

            target_idx = None
            if selected_code in code_to_index:
                target_idx = code_to_index[selected_code]
            elif 0 <= self.grid.GetGridCursorRow() < len(self.filtered_indices):
                target_idx = self.filtered_indices[self.grid.GetGridCursorRow()]
            if target_idx is not None:
                for item in self.data_to_tree_items.get(target_idx, []):
                    if item.IsOk():
                        self._reveal_tree_item(item)
                        break
        finally:
            self._suppress_tree_event = previous_suppression

    def _reveal_tree_item(self, item):
        """Expand ancestors, scroll to and select a tree item."""
        root = self.tree.GetRootItem()
        parent = self.tree.GetItemParent(item)
        while parent.IsOk() and parent != root:
            if not self.tree.IsExpanded(parent):
                self.tree.Expand(parent)
            parent = self.tree.GetItemParent(parent)
        self.tree.EnsureVisible(item)
        self.tree.SelectItem(item)

    def _select_tree_item(self, data_idx: int | None):
        if data_idx is None:
            return
        previous_suppression = self._suppress_tree_event
        self._suppress_tree_event = True
        try:
            for item in self.data_to_tree_items.get(data_idx, []):
                if not item.IsOk():
                    continue
                self._reveal_tree_item(item)
                break
        finally:
            self._suppress_tree_event = previous_suppression

    def _select_grid_row(self, data_idx: int):
        """Show a requirement in the grid, clearing filters if it is hidden."""
        if data_idx not in self.filtered_indices:
            self.txt_search.ChangeValue("")
            self.choice_filter_col.SetSelection(0)
            self._refresh_grid_view()
        if data_idx not in self.filtered_indices:
            return

        row = self.filtered_indices.index(data_idx)
        last_col = max(self.grid.GetNumberCols() - 1, 0)
        title_col = self.display_columns.index("title") if "title" in self.display_columns else min(1, last_col)
        self.grid.SelectBlock(row, 0, row, last_col, False)
        self.grid.MakeCellVisible(row, title_col)
        self.grid.SetGridCursor(row, title_col)

    def _on_tree_sel_changed(self, event):
        if self._suppress_tree_event or self._syncing_selection:
            event.Skip()
            return
        item = event.GetItem()
        data_idx = self.tree_item_to_data.get(item)
        if data_idx is None:
            event.Skip()
            return

        self._syncing_selection = True
        try:
            self._select_grid_row(data_idx)
        finally:
            self._syncing_selection = False
        self._update_status_bar()
        event.Skip()

    def _on_tree_item_activated(self, event):
        if self._suppress_tree_event:
            return
        data_idx = self.tree_item_to_data.get(event.GetItem())
        if data_idx is None:
            return
        self._syncing_selection = True
        try:
            self._select_grid_row(data_idx)
        finally:
            self._syncing_selection = False
        self.on_edit_text(None)
        event.Skip()

    def _on_grid_select_cell(self, event):
        if self._suppress_cell_event or self._syncing_selection:
            event.Skip()
            return
        row = event.GetRow()
        if 0 <= row < len(self.filtered_indices):
            self._syncing_selection = True
            try:
                last_col = max(self.grid.GetNumberCols() - 1, 0)
                self.grid.SelectBlock(row, 0, row, last_col, False)
                self._select_tree_item(self.filtered_indices[row])
            finally:
                self._syncing_selection = False
            self._update_status_bar()
        event.Skip()

    def on_expand_tree(self, event):
        for item in self._iter_tree_items():
            if item.IsOk():
                self.tree.Expand(item)

    def on_collapse_tree(self, event):
        for item in reversed(list(self._iter_tree_items())):
            if item.IsOk() and self.tree.GetChildrenCount(item) > 0:
                self.tree.Collapse(item)

    def on_toggle_tree(self, event):
        self.tree_visible = not self.tree_visible
        if self.tree_visible:
            self.splitter.SplitVertically(self.tree_panel, self.grid_panel, self.tree_sash_pos)
            self.splitter.SetMinimumPaneSize(240)
            self.splitter.SetSashGravity(0.0)
        else:
            if self.splitter.IsSplit():
                self.tree_sash_pos = self.splitter.GetSashPosition()
                self.splitter.Unsplit(self.tree_panel)
        self.mi_toggle_tree.Check(self.tree_visible)
        self.toolbar.ToggleTool(self.tool_toggle_tree.GetId(), self.tree_visible)
        wx.CallAfter(self._auto_stretch_columns)

    def _on_tree_sash_changed(self, event):
        if self.splitter.IsSplit():
            self.tree_sash_pos = self.splitter.GetSashPosition()
        event.Skip()

    # Light theme only (no system color change handler).

    def _style_cell(
        self,
        grid_r: int,
        c_idx: int,
        col_name: str,
        val: str,
        status: str = "",
    ):
        font = self.grid.GetDefaultCellFont()
        font.SetStrikethrough(False)
        self.grid.SetCellFont(grid_r, c_idx, font)
        self.grid.SetCellAlignment(grid_r, c_idx, wx.ALIGN_LEFT, wx.ALIGN_TOP)

        # id and status must stay on a single line; never auto-wrap them.
        if col_name in ("id", "status"):
            self.grid.SetCellRenderer(grid_r, c_idx, gridlib.GridCellStringRenderer())

        colour_spec = _status_colour_spec(status or (val if col_name == "status" else ""))
        self.grid.SetCellBackgroundColour(grid_r, c_idx, _as_wx_colour(colour_spec["row"]))
        self.grid.SetCellTextColour(grid_r, c_idx, wx.Colour(31, 35, 40))

        if col_name in ("title", "notes", "rationale"):
            self.grid.SetCellRenderer(grid_r, c_idx, MarkdownGridCellRenderer(self))
            self.grid.SetReadOnly(grid_r, c_idx, True)

        if col_name in ("id", "parents", "children"):
            if col_name in ("parents", "children"):
                self.grid.SetCellRenderer(grid_r, c_idx, MultilineGridCellRenderer())
            self.grid.SetReadOnly(grid_r, c_idx, True)
            return

        if col_name == "status":
            self.grid.SetCellBackgroundColour(grid_r, c_idx, _as_wx_colour(colour_spec["status_bg"]))
            self.grid.SetCellTextColour(grid_r, c_idx, _as_wx_colour(colour_spec["status_fg"]))
            self.grid.SetCellEditor(grid_r, c_idx, gridlib.GridCellChoiceEditor(STATUS_CHOICES, allowOthers=True))
            return

        # Custom columns are plain editable text by default (no markdown renderer).
        if self._is_custom_column(col_name):
            self.grid.SetReadOnly(grid_r, c_idx, False)

    def _auto_stretch_columns(self):
        num_cols = self.grid.GetNumberCols()
        if num_cols == 0:
            return
        self.grid.AutoSizeColumns(setAsMin=False)
        available = self.grid.GetClientSize().GetWidth() - self.grid.GetRowLabelSize() - 4
        if available <= 0:
            return
        total = sum(self.grid.GetColSize(c) for c in range(num_cols))
        if total < available:
            extra = (available - total) // num_cols
            for c in range(num_cols):
                self.grid.SetColSize(c, self.grid.GetColSize(c) + extra)
        self._autosize_rows_for_wrapped_text()

    def _autosize_rows_for_wrapped_text(self):
        if not self.display_columns:
            return
        default_h = self.grid.GetDefaultRowSize()
        for grid_r, data_idx in enumerate(self.filtered_indices):
            row = self.rows[data_idx]
            needed = default_h
            for c_idx, col_name in enumerate(self.display_columns):
                text = self._get_cell_display_value(row, col_name)
                if not text:
                    continue
                col_w = max(60, self.grid.GetColSize(c_idx))
                chars_per_line = max(12, col_w // 7)
                if col_name in ("id", "status"):
                    # These columns are rendered without wrapping, so they always
                    # occupy exactly one line regardless of width.
                    wrapped = 1
                else:
                    wrapped = 0
                    for ln in str(text).splitlines() or [""]:
                        wrapped += max(1, (len(ln) + chars_per_line - 1) // chars_per_line)
                # Markdown/math content tends to be taller.
                if col_name in ("title", "notes", "rationale"):
                    if "$$" in text:
                        wrapped += 2 * text.count("$$")
                    line_h = 18
                    pad = 10
                else:
                    line_h = 16
                    pad = 8
                needed = max(needed, line_h * max(1, wrapped) + pad)
            if self.grid.GetRowSize(grid_r) != needed:
                self.grid.SetRowSize(grid_r, needed)

    def _on_grid_resize(self, event):
        event.Skip()
        wx.CallAfter(self._auto_stretch_columns)

    def _update_status_bar(self):
        total = len(self.rows)
        shown = len(self.filtered_indices)
        self.SetStatusText(f"Showing {shown} of {total}", 0)

        visible_counts = {s: 0 for s in STATUS_CHOICES}
        total_counts = {s: 0 for s in STATUS_CHOICES}
        visible_indices = set(self.filtered_indices)
        for idx, r in enumerate(self.rows):
            key = self._status_key(r)
            if key not in total_counts:
                continue
            total_counts[key] += 1
            if idx in visible_indices:
                visible_counts[key] += 1

        s_parts = []
        for status in STATUS_CHOICES:
            visible = visible_counts[status]
            overall = total_counts[status]
            if status not in ("Draft", "Active") and not overall and not visible:
                continue
            if visible != overall:
                s_parts.append(f"{status}: {visible}/{overall}")
            else:
                s_parts.append(f"{status}: {overall}")
        status_text = f"Status — {' | '.join(s_parts)}" if s_parts else "Status — none"

        selected_idx = self._get_selected_data_index()
        if selected_idx is not None:
            req_id = self.rows[selected_idx]["values"].get("id", "").strip()
            if req_id:
                status_text += f"  |  Selected: {req_id}"
        self.SetStatusText(status_text, 1)

    def _generate_next_req_id(self) -> str:
        max_num = 0
        pad_width = 3
        pattern = re.compile(r"^REQ-(\d+)$", re.IGNORECASE)
        for r in self.rows:
            req_id = r["values"].get("id", "").strip()
            m = pattern.match(req_id)
            if m:
                digits = m.group(1)
                num = int(digits)
                if num > max_num:
                    max_num = num
                if len(digits) > pad_width:
                    pad_width = len(digits)
        next_num = max_num + 1
        return f"REQ-{next_num:0{pad_width}d}"

    def _get_selected_data_index(self) -> int | None:
        sel = self.grid.GetSelectedRows()
        grid_r = sel[0] if sel else self.grid.GetGridCursorRow()
        if grid_r < 0 or grid_r >= len(self.filtered_indices):
            return None
        return self.filtered_indices[grid_r]

    def _on_cell_changed(self, event):
        if self._suppress_cell_event:
            return
        grid_r = event.GetRow()
        c_idx = event.GetCol()
        if grid_r < 0 or grid_r >= len(self.filtered_indices):
            return
        col_name = self.display_columns[c_idx]
        if col_name in ("id", "parents", "children"):
            return

        data_idx = self.filtered_indices[grid_r]
        new_val = self.grid.GetCellValue(grid_r, c_idx)

        self.rows[data_idx]["values"][col_name] = new_val
        status = self.rows[data_idx]["values"].get("status", "").strip()
        self._style_cell(grid_r, c_idx, col_name, new_val, status)
        self._set_dirty(True)
        self._update_status_bar()
        if col_name in ("id", "title", "status"):
            wx.CallAfter(self._refresh_grid_view)
        else:
            wx.CallAfter(self._auto_stretch_columns)

    def _on_header_click(self, event):
        col = event.GetCol()
        if col < 0:
            event.Skip()
            return
        if self.sort_col_idx == col:
            self.sort_ascending = not self.sort_ascending
        else:
            self.sort_col_idx = col
            self.sort_ascending = True
        self._refresh_grid_view()

    def _on_cell_dclick(self, event):
        grid_r = event.GetRow()
        c_idx = event.GetCol()
        if grid_r < 0 or c_idx < 0 or c_idx >= len(self.display_columns):
            event.Skip()
            return
        col_name = self.display_columns[c_idx]
        if col_name == "parents":
            self.on_edit_relations("parents")
            return
        if col_name == "children":
            self.on_edit_relations("children")
            return
        if col_name in ("title", "notes", "rationale"):
            self.on_edit_text(None)
            return
        event.Skip()

    def on_add_row(self, event):
        if not self.repo_path:
            return
        next_id = self._generate_next_req_id()
        vals = {c: "" for c in self.db_columns}
        vals["id"] = next_id
        if "status" in vals:
            vals["status"] = "Draft"

        self.rows.append(
            {
                "rowid": None,
                "filename": _requirement_filename(vals.get("id", "")),
                "values": vals,
            }
        )
        self._set_dirty(True)
        self._refresh_grid_view()

        self._reveal_requirement(len(self.rows) - 1)

    def on_duplicate_row(self, event):
        if not self.repo_path:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            wx.MessageBox("Select a requirement row to duplicate.", "No Row Selected", wx.OK | wx.ICON_INFORMATION)
            return

        src = self.rows[data_idx]["values"]
        next_id = self._generate_next_req_id()
        vals = dict(src)
        vals["id"] = next_id

        self.rows.append(
            {
                "rowid": None,
                "filename": _requirement_filename(vals.get("id", "")),
                "values": vals,
            }
        )
        self._set_dirty(True)
        self._refresh_grid_view()

        self._reveal_requirement(len(self.rows) - 1)

    def on_delete_row(self, event):
        if not self.repo_path:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return

        if self.grid.IsCellEditControlShown():
            self.grid.HideCellEditControl()

        row_vals = self.rows[data_idx]["values"]
        if "status" in row_vals and row_vals["status"].strip().lower() != "deleted":
            row_vals["status"] = "Deleted"
            self._set_dirty(True)
            self._refresh_grid_view()

    def on_edit_text(self, event):
        if not self.repo_path:
            return
        data_idx = self._get_selected_data_index()
        if data_idx is None:
            return
        c_idx = self.grid.GetGridCursorCol()
        if c_idx < 0 or c_idx >= len(self.display_columns):
            c_idx = self.display_columns.index("notes") if "notes" in self.display_columns else 0
        col_name = self.display_columns[c_idx]
        if col_name in ("id", "parents", "children", "status"):
            fallback = "notes" if "notes" in self.display_columns else "title"
            col_name = fallback
            c_idx = self.display_columns.index(col_name)

        # Only open multiline editor for markdown/multiline fields.
        if col_name not in ("title", "notes", "rationale"):
            return

        req_id = self.rows[data_idx]["values"].get("id", "")
        current_val = self.rows[data_idx]["values"].get(col_name, "")
        dlg = MultiLineTextDialog(self, f"Edit {col_name} ({req_id})", current_val)
        if dlg.ShowModal() == wx.ID_OK:
            new_val = dlg.get_text()
            if new_val != current_val:
                self.rows[data_idx]["values"][col_name] = new_val
                self._set_dirty(True)
                self._refresh_grid_view()
        dlg.Destroy()

    def on_add_custom_column(self, event):
        if not self.repo_path:
            return
        with wx.TextEntryDialog(
            self,
            "Custom column name (letters, numbers, spaces, _, -):",
            "Add Custom Column",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = self._normalize_column_name(dlg.GetValue())
        if not name:
            wx.MessageBox("Column name cannot be empty.", "Invalid Column Name", wx.OK | wx.ICON_WARNING)
            return

        reserved = {c.lower() for c in self.BASE_COLUMNS + self.VIRTUAL_COLUMNS}
        if name.lower() in reserved or name.lower() in {c.lower() for c in self.custom_columns}:
            wx.MessageBox(f"Column '{name}' already exists or is reserved.", "Invalid Column Name", wx.OK | wx.ICON_WARNING)
            return

        self.custom_columns.append(name)
        self._refresh_column_model()
        self._set_dirty(True)
        self._refresh_grid_view()

    def on_remove_custom_column(self, event):
        if not self.repo_path:
            return
        if not self.custom_columns:
            wx.MessageBox("There are no custom columns to remove.", "Remove Custom Column", wx.OK | wx.ICON_INFORMATION)
            return
        with wx.SingleChoiceDialog(
            self,
            "Select a custom column to remove. This deletes its data from all requirements.",
            "Remove Custom Column",
            self.custom_columns,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            col = dlg.GetStringSelection()
        if not col:
            return
        res = wx.MessageBox(
            f"Remove custom column '{col}' from all requirements?",
            "Confirm Remove Column",
            wx.YES_NO | wx.ICON_WARNING,
        )
        if res != wx.YES:
            return
        self.custom_columns = [c for c in self.custom_columns if c != col]
        for row in self.rows:
            row["values"].pop(col, None)
        self._refresh_column_model()
        self._set_dirty(True)
        self._refresh_grid_view()

    def _has_path(self, start_code: str, target_code: str) -> bool:
        """Returns True if target_code is reachable from start_code following child -> parent edges."""
        visited = set()
        stack = [start_code]
        while stack:
            curr = stack.pop()
            if curr == target_code:
                return True
            if curr in visited:
                continue
            visited.add(curr)
            for (c, p) in self.parent_links:
                if c == curr and p not in visited:
                    stack.append(p)
        return False

    def on_edit_relations(self, mode: str):
        if not self.repo_path:
            return
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        data_idx = self._get_selected_data_index()
        if data_idx is None:
            wx.MessageBox("Select a requirement row first.", "No Row Selected", wx.OK | wx.ICON_INFORMATION)
            return

        row_vals = self.rows[data_idx]["values"]
        req_id = row_vals.get("id", "").strip()
        req_title = row_vals.get("title", "").strip()
        if not req_id:
            wx.MessageBox(
                "Please assign a non-empty id before linking parents or children.",
                "Missing Requirement ID",
                wx.OK | wx.ICON_WARNING,
            )
            return

        # Build candidate list excluding self and preventing direct/indirect cycles
        candidates: list[tuple[str, str]] = []
        for r in self.rows:
            other_id = r["values"].get("id", "").strip()
            other_title = r["values"].get("title", "").strip()
            if not other_id or other_id == req_id:
                continue
            if mode == "parents":
                # Adding edge (req_id -> other_id) would create cycle if other_id already reaches req_id
                if self._has_path(other_id, req_id):
                    continue
            else:
                # Adding edge (other_id -> req_id) would create cycle if req_id already reaches other_id
                if self._has_path(req_id, other_id):
                    continue
            candidates.append((other_id, other_title))

        candidates.sort(key=lambda item: item[0].lower())
        if not candidates:
            wx.MessageBox(
                "No other valid requirements are available to link.",
                "No Candidates",
                wx.OK | wx.ICON_INFORMATION,
            )
            return

        current_related = set(
            self._get_parents_for(req_id) if mode == "parents" else self._get_children_for(req_id)
        )

        dlg = RelationEditorDialog(self, req_id, req_title, mode, candidates, current_related)
        if dlg.ShowModal() == wx.ID_OK:
            chosen = set(dlg.get_selected_codes())
            if chosen != current_related:
                if mode == "parents":
                    self.parent_links = {(c, p) for (c, p) in self.parent_links if c != req_id}
                    for p_code in chosen:
                        self.parent_links.add((req_id, p_code))
                else:
                    self.parent_links = {(c, p) for (c, p) in self.parent_links if p != req_id}
                    for c_code in chosen:
                        self.parent_links.add((c_code, req_id))
                self._set_dirty(True)
                self._refresh_grid_view()
        dlg.Destroy()

    def on_reload(self, event):
        if not self.repo_path:
            return
        if self.dirty:
            res = wx.MessageBox(
                "Discard all unsaved changes and reload from the repository?",
                "Confirm Reload",
                wx.YES_NO | wx.ICON_WARNING,
            )
            if res != wx.YES:
                return
        self.load_requirements()

    def on_save_changes(self, event):
        self.save_changes()

    def save_changes(self, interactive: bool = True) -> bool:
        if not self.repo_path:
            return False

        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        issues = _validate_rows(self.rows, self.parent_links, self.protected_files)
        errors = [issue for issue in issues if issue.level == "error"]
        warnings = [str(issue) for issue in issues if issue.level == "warning"]
        if errors:
            wx.MessageBox(
                "Fix these problems before saving:\n\n" + "\n".join(str(item) for item in errors),
                "Validation Error",
                wx.OK | wx.ICON_ERROR,
            )
            return False

        try:
            plan = _build_write_plan(
                self.repo_path, self.rows, self.parent_links, self.protected_files
            )
            transaction = RequirementWriteTransaction(self.repo_path, plan)
        except (OSError, ValueError, RuntimeError) as exc:
            wx.MessageBox(f"Failed to prepare requirement files:\n{exc}", "Save Error", wx.OK | wx.ICON_ERROR)
            return False

        message = "Update requirements from pyreqs"
        try:
            if interactive and (transaction.changed or warnings):
                dialog = SaveChangesDialog(self, transaction.diff, warnings, message)
                if dialog.ShowModal() != wx.ID_OK:
                    transaction.rollback()
                    return False
                message = dialog.get_message() or message
                dialog.Destroy()

            result = transaction.commit(message)
            if not result.ok:
                transaction.rollback()
                wx.MessageBox(
                    f"Failed to commit changes:\n{result.message}",
                    "Save Error",
                    wx.OK | wx.ICON_ERROR,
                )
                return False

            self.load_requirements(show_warnings=False)
            if result.changed:
                wx.MessageBox(
                    "Requirements saved and committed"
                    + (f" ({result.commit_hash})." if result.commit_hash else "."),
                    "Saved",
                    wx.OK | wx.ICON_INFORMATION,
                )
            else:
                wx.MessageBox("No changes to commit.", "Saved", wx.OK | wx.ICON_INFORMATION)
            if warnings:
                wx.MessageBox(
                    "Notes:\n\n" + "\n".join(warnings),
                    "Save Warnings",
                    wx.OK | wx.ICON_WARNING,
                )
            return True
        except (OSError, ValueError, RuntimeError) as exc:
            transaction.rollback()
            wx.MessageBox(f"Failed to save requirement files:\n{exc}", "Save Error", wx.OK | wx.ICON_ERROR)
            return False
        finally:
            transaction.close()

    def on_export_csv(self, event):
        if not self.repo_path:
            return
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        with wx.FileDialog(
            self,
            "Export Requirements to CSV",
            defaultFile="requirements.csv",
            wildcard="CSV Files (*.csv)|*.csv|All Files (*.*)|*.*",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()

        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(self.display_columns)
                for data_idx in self.filtered_indices:
                    row_dict = self.rows[data_idx]
                    writer.writerow([self._get_cell_display_value(row_dict, c) for c in self.display_columns])
            wx.MessageBox(f"Exported {len(self.filtered_indices)} row(s) to {path}.", "Export Complete", wx.OK | wx.ICON_INFORMATION)
        except OSError as e:
            wx.MessageBox(f"Failed to export CSV:\n{e}", "Export Error", wx.OK | wx.ICON_ERROR)

    def on_generate_pdf(self, event):
        if not self.repo_path:
            return
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()

        with wx.FileDialog(
            self,
            "Generate PDF Requirements Document",
            defaultFile="requirements.pdf",
            wildcard="PDF Files (*.pdf)|*.pdf|All Files (*.*)|*.*",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath().strip()
        if not path:
            return

        try:
            visible_rows = [self.rows[idx] for idx in self.filtered_indices]
            visible_ids = {
                row["values"].get("id", "").strip() for row in visible_rows
            }
            visible_links = {
                (child, parent)
                for child, parent in self.parent_links
                if child in visible_ids and parent in visible_ids
            }
            document = _PdfDocument()
            _build_requirements_pdf(
                document, visible_rows, visible_links, self.repo_path
            )
            document.save(path)
        except (OSError, UnicodeError, ValueError, zlib.error) as exc:
            wx.MessageBox(f"Failed to generate PDF:\n{exc}", "PDF Error", wx.OK | wx.ICON_ERROR)
            return

        note = ""
        if any("```plantuml" in str(row.get("values", {})).lower() for row in visible_rows):
            note = "\n\nNote: " + plantuml_status()
        hidden = len(self.rows) - len(visible_rows)
        scope = f"{len(visible_rows)} visible requirement(s)"
        if hidden:
            scope += f" ({hidden} hidden by filters)"
        wx.MessageBox(
            f"Generated PDF document with {scope}:\n{path}{note}",
            "PDF Generated",
            wx.OK | wx.ICON_INFORMATION,
        )

    def on_edit_title_page(self, event):
        if not self.repo_path:
            return

        raw_metadata = _load_title_metadata(self.repo_path)
        title, subtitle, fields = _title_page_content(raw_metadata)
        dialog = TitlePageDialog(self, title, subtitle, fields)
        if dialog.ShowModal() != wx.ID_OK:
            dialog.Destroy()
            return
        edited = dialog.get_metadata()
        dialog.Destroy()

        metadata = merge_title_metadata(
            raw_metadata,
            edited.get("title", ""),
            edited.get("subtitle", ""),
            list(edited.get("fields", {}).items()),
        )

        try:
            result = _save_title_metadata(self.repo_path, metadata)
        except OSError as exc:
            wx.MessageBox(
                f"Failed to save title page:\n{exc}",
                "Save Error",
                wx.OK | wx.ICON_ERROR,
            )
            return
        if not result.ok:
            wx.MessageBox(
                f"Failed to commit title page:\n{result.message}",
                "Save Error",
                wx.OK | wx.ICON_ERROR,
            )
            return

        if result.changed:
            detail = f" ({result.commit_hash})." if result.commit_hash else "."
            wx.MessageBox(
                "Title page saved and committed" + detail,
                "Saved",
                wx.OK | wx.ICON_INFORMATION,
            )
        else:
            wx.MessageBox(
                "No changes to commit.",
                "Saved",
                wx.OK | wx.ICON_INFORMATION,
            )

    def on_import_csv(self, event):
        if not self.repo_path:
            return
        if not self._confirm_discard_changes():
            return

        with wx.FileDialog(
            self,
            "Import Requirements from CSV",
            wildcard="CSV Files (*.csv)|*.csv|All Files (*.*)|*.*",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()

        try:
            with open(path, "r", newline="", encoding="utf-8-sig") as f:
                reader = list(csv.reader(f))
            if not reader:
                return

            raw_header = [h.strip() for h in reader[0]]
            header = [h.lower() for h in raw_header]
            editable_cols = [c for c in self.db_columns if c != "id"]
            known_cols = {c.lower() for c in self.db_columns + self.VIRTUAL_COLUMNS}
            has_header = any(h in known_cols for h in header)
            data_rows = reader[1:] if has_header else reader

            # Add unknown CSV columns as custom columns.
            if has_header:
                reserved = {c.lower() for c in self.BASE_COLUMNS + self.VIRTUAL_COLUMNS}
                added_custom = False
                for original_name in raw_header:
                    norm = self._normalize_column_name(original_name)
                    if not norm:
                        continue
                    low = norm.lower()
                    if low in reserved or low in {c.lower() for c in self.db_columns}:
                        continue
                    self.custom_columns.append(norm)
                    self.db_columns.append(norm)
                    added_custom = True
                if added_custom:
                    self._refresh_column_model()

            existing_ids = {r["values"].get("id", "").strip().lower() for r in self.rows}
            imported_count = 0
            skipped_count = 0
            pending_parent_links: list[tuple[str, str]] = []

            for raw in data_rows:
                if not any(cell.strip() for cell in raw):
                    continue
                row_map = {}
                if has_header:
                    for idx, col_name in enumerate(header):
                        if idx < len(raw):
                            row_map[col_name] = raw[idx].strip()
                            norm = self._normalize_column_name(raw_header[idx])
                            if norm:
                                row_map[norm.lower()] = raw[idx].strip()
                else:
                    for idx, col_name in enumerate(editable_cols):
                        if idx < len(raw):
                            row_map[col_name] = raw[idx].strip()

                req_id = row_map.get("id", "").strip()
                if not req_id:
                    req_id = self._generate_next_req_id()
                if req_id.lower() in existing_ids:
                    skipped_count += 1
                    continue

                vals = {col: "" for col in self.db_columns}
                vals["id"] = req_id
                vals["title"] = row_map.get("title", "").strip() or f"Imported {req_id}"
                vals["reference"] = row_map.get("reference", "").strip()
                vals["status"] = row_map.get("status", "").strip() or "Draft"
                vals["notes"] = row_map.get("notes", "").strip()
                vals["rationale"] = row_map.get("rationale", "").strip()
                # Populate custom/other known columns from CSV.
                for col in self.db_columns:
                    if col in vals and vals[col]:
                        continue
                    if col in ("id", "title", "reference", "status", "rationale", "notes"):
                        continue
                    raw_val = row_map.get(col.lower(), "")
                    if raw_val:
                        vals[col] = raw_val
                self.rows.append(
                    {
                        "rowid": None,
                        "filename": _requirement_filename(req_id),
                        "values": vals,
                    }
                )
                existing_ids.add(req_id.lower())
                imported_count += 1

                parents_raw = row_map.get("parents", "")
                if parents_raw:
                    for p in re.split(r"[,\n]+", parents_raw):
                        p_clean = p.strip()
                        if p_clean and p_clean != req_id:
                            pending_parent_links.append((req_id, p_clean))

            for c_id, p_id in pending_parent_links:
                if p_id.lower() in existing_ids:
                    self.parent_links.add((c_id, p_id))

            self._set_dirty(True)
            self._refresh_grid_view()
            wx.MessageBox(
                f"Imported {imported_count} requirement(s) into memory. "
                f"Skipped {skipped_count} duplicate(s). Use Save and Commit to write files.",
                "Import Complete",
                wx.OK | wx.ICON_INFORMATION,
            )
        except OSError as e:
            wx.MessageBox(f"Failed to import CSV:\n{e}", "Import Error", wx.OK | wx.ICON_ERROR)

    def on_show_documentation(self, event):
        dialog = DocumentationDialog(self)
        dialog.ShowModal()
        dialog.Destroy()

    def _on_filter_changed(self, event):
        # Debounce grid rebuilds while the user types.
        self._filter_timer.Start(120, oneShot=True)

    def _on_filter_timer(self, event):
        self._refresh_grid_view()

    def _on_clear_filter(self, event):
        self._filter_timer.Stop()
        self.txt_search.SetValue("")
        self.choice_filter_col.SetSelection(0)
        self._clear_hierarchy_filters(refresh=False)
        self._refresh_grid_view()

    def _on_escape(self, event):
        if self.grid.IsCellEditControlShown():
            self.grid.HideCellEditControl()
        elif (
            self.txt_search.GetValue()
            or self.choice_filter_col.GetSelection() > 0
            or any(self.hierarchy_visible.values())
        ):
            self._on_clear_filter(None)

    def on_close(self, event):
        if event.CanVeto() and not self._confirm_discard_changes():
            event.Veto()
            return
        event.Skip()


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
