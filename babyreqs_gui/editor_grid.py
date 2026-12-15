"""Requirement grid: filtering, sorting, rendering and status display."""

from __future__ import annotations

import re

import wx

from babyreqs_core import STATUS_CHOICES, Status

from .constants import HIERARCHY_FILTERS


class EditorGridMixin:
    def _get_parents_for(self, req_id: str) -> list[str]:
        return self.table_model.parents_of(req_id)

    def _get_children_for(self, req_id: str) -> list[str]:
        return self.table_model.children_of(req_id)

    def _get_cell_display_value(self, row_dict, col_name: str) -> str:
        return self.table_model.display_value(row_dict, col_name)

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
                row.values.setdefault(col, "")

    def _status_key(self, row_dict) -> str:
        return self.table_model.status_key(row_dict)

    def _is_row_status_visible(self, row_dict) -> bool:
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
        for status in Status:
            visible = status.value not in ("Deleted", "Deferred")
            self.status_visible[status.value] = visible
            button = self.status_toggle_buttons.get(status.value)
            if button is not None and bool(button.GetValue()) != visible:
                button.SetValue(visible)

    def _filtered_indices_for_controls(
        self,
        *,
        status_visible: dict[str, bool] | None = None,
        hierarchy_visible: dict[str, bool] | None = None,
        search_term: str | None = None,
    ) -> list[int]:
        """Compute visible rows from the current filter controls and row data."""

        sort_column = None
        if self.sort_col_idx is not None and 0 <= self.sort_col_idx < len(self.display_columns):
            sort_column = self.display_columns[self.sort_col_idx]
        return self.table_model.visible_indices(
            status_visible=self.status_visible if status_visible is None else status_visible,
            hierarchy_visible=(
                self.hierarchy_visible if hierarchy_visible is None else hierarchy_visible
            ),
            search_term=self.txt_search.GetValue() if search_term is None else search_term,
            filter_column=self.choice_filter_col.GetStringSelection(),
            sort_column=sort_column,
            sort_ascending=self.sort_ascending,
        )

    def _reveal_requirement(self, data_idx: int):
        """Select a newly added row when it is already visible."""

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
        return self.table_model.sort_key(val)

    def _refresh_grid_view(self):
        if self.grid.IsCellEditControlShown():
            self.grid.SaveEditControlValue()
            self.grid.HideCellEditControl()
        self._pending_cell_refresh = None

        previous_idx = self._get_selected_data_index()
        previous_col = self.grid.GetGridCursorCol() if self.grid.GetNumberRows() else -1
        previous_selection = self.grid.GetSelectedRows()
        previous_view = self.grid.GetViewStart()

        self._md_cell_cache.clear()
        self.filtered_indices = self._filtered_indices_for_controls()

        self._suppress_cell_event = True
        self.grid.BeginBatch()
        try:
            if self.grid.GetNumberRows() > 0:
                self.grid.DeleteRows(0, self.grid.GetNumberRows())
            # Keep existing columns so user-adjusted widths survive refreshes.
            # Only rebuild them when the column set actually changes.
            if self.grid.GetNumberCols() != len(self.display_columns):
                if self.grid.GetNumberCols() > 0:
                    self.grid.DeleteCols(0, self.grid.GetNumberCols())
                self.grid.AppendCols(len(self.display_columns))
            for c_idx, col_name in enumerate(self.display_columns):
                label = (
                    "Parents"
                    if col_name == "parents"
                    else ("Children" if col_name == "children" else col_name)
                )
                if self.sort_col_idx == c_idx:
                    label += " ▲" if self.sort_ascending else " ▼"
                self.grid.SetColLabelValue(c_idx, label)

            if self.filtered_indices:
                self.grid.AppendRows(len(self.filtered_indices))
                for grid_r, data_idx in enumerate(self.filtered_indices):
                    row_dict = self.rows[data_idx]
                    for c_idx, col_name in enumerate(self.display_columns):
                        val = self._get_cell_display_value(row_dict, col_name)
                        status = row_dict.values.get("status", "").strip()
                        self.grid.SetCellValue(grid_r, c_idx, val)
                        self._style_cell(grid_r, c_idx, col_name, val, status)

            self._autosize_rows_for_wrapped_text()
            self.grid.Scroll(*previous_view)
            if previous_idx is not None and previous_idx in self.filtered_indices:
                grid_r = self.filtered_indices.index(previous_idx)
                col = previous_col
                if col < 0 or col >= len(self.display_columns):
                    col = 0
                self.grid.SetGridCursor(grid_r, col)
                if previous_selection:
                    self.grid.SelectRow(grid_r, True)
                self.grid.MakeCellVisible(grid_r, col)
        finally:
            self.grid.EndBatch()
            self._suppress_cell_event = False

        self._refresh_tree_view()
        self._update_status_bar()

    # Light theme only (no system color change handler).

    def _style_cell(
        self,
        grid_r: int,
        c_idx: int,
        col_name: str,
        val: str,
        status: str = "",
    ):
        self.grid_view.style_cell(grid_r, c_idx, col_name, val, status)

    def _auto_stretch_columns(self):
        self.grid_view.auto_stretch_columns(self.display_columns, self.filtered_indices)

    def _autosize_rows_for_wrapped_text(self):
        self.grid_view.autosize_rows_for_wrapped_text(
            self.display_columns, self.filtered_indices
        )

    def _refresh_column_layout(self, force: bool = False):
        """Reflow column widths and wrapped row heights after a size change.

        Widths are only recalculated when the grid's client width actually
        changes (or ``force`` is set).  Editor and scrollbar visibility also
        produce size events and must not resize the columns.
        """

        if self.grid.IsCellEditControlShown():
            self._pending_column_layout = True
            self._pending_column_force = self._pending_column_force or force
            self._schedule_pending_flush()
            return
        width = self.grid.GetClientSize().GetWidth()
        if force or self._last_grid_width != width:
            self._last_grid_width = width
            self._auto_stretch_columns()
        self._autosize_rows_for_wrapped_text()

    def _on_grid_editor_hidden(self, event):
        event.Skip()
        wx.CallAfter(self._flush_pending_grid_work)

    def _schedule_pending_flush(self):
        if self._pending_flush_scheduled:
            return
        self._pending_flush_scheduled = True
        wx.CallLater(200, self._check_pending_grid_work)

    def _check_pending_grid_work(self):
        self._pending_flush_scheduled = False
        if self.grid.IsCellEditControlShown():
            if self._pending_cell_refresh is not None or self._pending_column_layout:
                self._schedule_pending_flush()
            return
        self._flush_pending_grid_work()

    def _flush_pending_grid_work(self):
        """Apply refreshes that were deferred while a cell editor was open."""

        if self.grid.IsCellEditControlShown():
            return
        pending = self._pending_cell_refresh
        self._pending_cell_refresh = None
        if pending is not None:
            self._after_cell_edit(*pending)
        if self._pending_column_layout:
            force = self._pending_column_force
            self._pending_column_layout = False
            self._pending_column_force = False
            self._refresh_column_layout(force=force)

    def _on_grid_resize(self, event):
        event.Skip()
        wx.CallAfter(self._refresh_column_layout)

    def _update_status_bar(self):
        total = len(self.rows)
        shown = len(self.filtered_indices)
        self.SetStatusText(f"Showing {shown} of {total}", 0)

        visible_counts = {s.value: 0 for s in Status}
        total_counts = {s.value: 0 for s in Status}
        visible_indices = set(self.filtered_indices)
        for idx, requirement in enumerate(self.rows):
            key = self._status_key(requirement)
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
            req_id = self.rows[selected_idx].id
            if req_id:
                status_text += f"  |  Selected: {req_id}"
        self.SetStatusText(status_text, 1)

    def _generate_next_req_id(self) -> str:
        return self.table_model.next_requirement_id()

    def _get_selected_data_index(self) -> int | None:
        sel = self.grid.GetSelectedRows()
        grid_r = sel[0] if sel else self.grid.GetGridCursorRow()
        if grid_r < 0 or grid_r >= len(self.filtered_indices):
            return None
        return self.filtered_indices[grid_r]

    def _refresh_status_edit(self, data_idx: int):
        """Repaint a status edit in place when filtering and ordering are unchanged."""

        new_indices = self._filtered_indices_for_controls()
        if new_indices != self.filtered_indices:
            self._refresh_grid_view()
            return

        if data_idx in self.filtered_indices:
            grid_r = self.filtered_indices.index(data_idx)
            row = self.rows[data_idx]
            status = row.values.get("status", "").strip()
            self._suppress_cell_event = True
            try:
                for c_idx, col_name in enumerate(self.display_columns):
                    self._style_cell(
                        grid_r,
                        c_idx,
                        col_name,
                        self._get_cell_display_value(row, col_name),
                        status,
                    )
            finally:
                self._suppress_cell_event = False

        self._refresh_tree_view()
        self._update_status_bar()

    def _after_cell_edit(self, data_idx: int, col_name: str):
        """Refresh after an edit without changing the active filters."""

        if self.grid.IsCellEditControlShown():
            self._pending_cell_refresh = (data_idx, col_name)
            self._schedule_pending_flush()
            return
        if col_name == "status":
            self._refresh_status_edit(data_idx)
        elif col_name in ("id", "title"):
            self._refresh_grid_view()
        else:
            self._autosize_rows_for_wrapped_text()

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

        self.rows[data_idx].values[col_name] = new_val
        status = self.rows[data_idx].values.get("status", "").strip()
        # Replacing the status renderer/editor while the drop-down is open
        # would close it; the deferred refresh repaints once editing ends.
        if not self.grid.IsCellEditControlShown():
            self._style_cell(grid_r, c_idx, col_name, new_val, status)
        self._set_dirty(True)
        self._update_status_bar()
        wx.CallAfter(self._after_cell_edit, data_idx, col_name)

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
            self.on_edit_text(None, col_name)
            return
        event.Skip()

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
