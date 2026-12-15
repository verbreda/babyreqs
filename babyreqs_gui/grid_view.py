"""wxPython view for the requirement grid.

The view owns the ``wx.grid.Grid`` widget and the pure rendering mechanics;
filtering decisions live in :mod:`babyreqs_gui.models`.
"""

from __future__ import annotations

import wx
import wx.grid as gridlib

from babyreqs_core import ColumnKind, Status, column_spec, status_colour_spec

from .renderers import (
    MarkdownGridCellRenderer,
    MultilineGridCellRenderer,
    _as_wx_colour,
)


class RequirementsGridView:
    """Owns and renders the requirement grid widget."""

    def __init__(self, owner, parent, model):
        self.owner = owner
        self.model = model
        self.grid = self._build(parent)

    def _build(self, parent) -> gridlib.Grid:
        grid = gridlib.Grid(parent)
        grid.CreateGrid(0, 0)
        grid.EnableEditing(True)
        grid.SetRowLabelSize(42)
        grid.SetDefaultRowSize(34, resizeExistingRows=True)
        grid.SetDefaultCellAlignment(wx.ALIGN_LEFT, wx.ALIGN_TOP)
        grid.SetDefaultRenderer(gridlib.GridCellAutoWrapStringRenderer())

        # wxGrid 4.3+ lets the label windows be resized interactively. Dragging
        # the column label height can grow the header until it fills half the
        # window, and that is awkward to undo, so keep the header fixed. The
        # methods do not exist in older wxPython releases, where label resizing
        # was not supported anyway.
        for method_name in ("DisableDragColLabelSize", "DisableDragRowLabelSize"):
            disable = getattr(grid, method_name, None)
            if callable(disable):
                disable()

        owner = self.owner
        grid.Bind(gridlib.EVT_GRID_CELL_CHANGED, owner._on_cell_changed)
        grid.Bind(gridlib.EVT_GRID_EDITOR_HIDDEN, owner._on_grid_editor_hidden)
        grid.Bind(gridlib.EVT_GRID_LABEL_LEFT_CLICK, owner._on_header_click)
        grid.Bind(gridlib.EVT_GRID_CELL_LEFT_DCLICK, owner._on_cell_dclick)
        grid.Bind(gridlib.EVT_GRID_SELECT_CELL, owner._on_grid_select_cell)
        grid.Bind(gridlib.EVT_GRID_CELL_RIGHT_CLICK, owner._on_grid_right_click)
        grid.Bind(gridlib.EVT_GRID_LABEL_RIGHT_CLICK, owner._on_grid_label_right_click)
        grid.Bind(wx.EVT_SIZE, owner._on_grid_resize)
        return grid

    def style_cell(
        self,
        grid_r: int,
        c_idx: int,
        col_name: str,
        val: str,
        status: str = "",
    ) -> None:
        grid = self.grid
        spec = column_spec(col_name)
        font = grid.GetDefaultCellFont()
        font.SetStrikethrough(False)
        grid.SetCellFont(grid_r, c_idx, font)
        grid.SetCellAlignment(grid_r, c_idx, wx.ALIGN_LEFT, wx.ALIGN_TOP)

        # id and status must stay on a single line; never auto-wrap them.
        if spec.kind in (ColumnKind.ID, ColumnKind.STATUS):
            grid.SetCellRenderer(grid_r, c_idx, gridlib.GridCellStringRenderer())

        colour_spec = status_colour_spec(
            status or (val if spec.kind is ColumnKind.STATUS else "")
        )
        grid.SetCellBackgroundColour(grid_r, c_idx, _as_wx_colour(colour_spec["row"]))
        grid.SetCellTextColour(grid_r, c_idx, wx.Colour(31, 35, 40))

        if spec.kind is ColumnKind.MARKDOWN:
            grid.SetCellRenderer(grid_r, c_idx, MarkdownGridCellRenderer(self.owner))
            grid.SetReadOnly(grid_r, c_idx, True)
            return

        if spec.kind is ColumnKind.RELATION:
            grid.SetCellRenderer(grid_r, c_idx, MultilineGridCellRenderer())
            grid.SetReadOnly(grid_r, c_idx, True)
            return

        if spec.kind is ColumnKind.ID:
            grid.SetReadOnly(grid_r, c_idx, True)
            return

        if spec.kind is ColumnKind.STATUS:
            grid.SetCellBackgroundColour(grid_r, c_idx, _as_wx_colour(colour_spec["status_bg"]))
            grid.SetCellTextColour(grid_r, c_idx, _as_wx_colour(colour_spec["status_fg"]))
            grid.SetCellEditor(
                grid_r,
                c_idx,
                gridlib.GridCellChoiceEditor(
                    [status.value for status in Status],
                    allowOthers=True,
                ),
            )
            return

        # Text and custom columns are plain editable text by default.
        if spec.kind is ColumnKind.CUSTOM:
            grid.SetReadOnly(grid_r, c_idx, False)

    def auto_stretch_columns(self, display_columns, filtered_indices) -> None:
        grid = self.grid
        num_cols = grid.GetNumberCols()
        if num_cols == 0:
            return
        grid.AutoSizeColumns(setAsMin=False)
        available = grid.GetClientSize().GetWidth() - grid.GetRowLabelSize() - 4
        if available > 0:
            total = sum(grid.GetColSize(c) for c in range(num_cols))
            if total < available:
                extra = (available - total) // num_cols
                for c in range(num_cols):
                    grid.SetColSize(c, grid.GetColSize(c) + extra)

    def autosize_rows_for_wrapped_text(self, display_columns, filtered_indices) -> None:
        grid = self.grid
        if not display_columns:
            return
        default_h = grid.GetDefaultRowSize()
        for grid_r, data_idx in enumerate(filtered_indices):
            row = self.model.rows[data_idx]
            needed = default_h
            for c_idx, col_name in enumerate(display_columns):
                text = self.model.display_value(row, col_name)
                if not text:
                    continue
                col_w = max(60, grid.GetColSize(c_idx))
                chars_per_line = max(12, col_w // 7)
                spec = column_spec(col_name)
                if spec.kind in (ColumnKind.ID, ColumnKind.STATUS):
                    wrapped = 1
                else:
                    wrapped = 0
                    for line in str(text).splitlines() or [""]:
                        wrapped += max(
                            1, (len(line) + chars_per_line - 1) // chars_per_line
                        )
                if spec.kind is ColumnKind.MARKDOWN:
                    if "$$" in text:
                        wrapped += 2 * text.count("$$")
                    line_h = 18
                    pad = 10
                else:
                    line_h = 16
                    pad = 8
                needed = max(needed, line_h * max(1, wrapped) + pad)
            if grid.GetRowSize(grid_r) != needed:
                grid.SetRowSize(grid_r, needed)
