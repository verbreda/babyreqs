"""Requirement hierarchy tree and tree/grid selection synchronisation."""

from __future__ import annotations

import wx

from babyreqs_core import status_colour_spec

from .renderers import _as_wx_colour


class EditorTreeMixin:
    # ------------------------------------------------------------------
    # Hierarchy tree
    # ------------------------------------------------------------------

    def _iter_tree_items(self):
        return self.tree_view.iter_items()

    def _capture_tree_state(self) -> tuple[set[str], str | None]:
        expanded_codes: set[str] = set()
        for item in self._iter_tree_items():
            if not item.IsOk() or not self.tree.IsExpanded(item):
                continue
            data_idx = self.tree_item_to_data.get(item)
            if data_idx is None or data_idx >= len(self.rows):
                continue
            req_id = self.rows[data_idx].id
            if req_id:
                expanded_codes.add(req_id)

        selected_code = None
        selected_item = self.tree.GetSelection()
        if selected_item.IsOk():
            data_idx = self.tree_item_to_data.get(selected_item)
            if data_idx is not None and data_idx < len(self.rows):
                selected_code = self.rows[data_idx].id or None
        return expanded_codes, selected_code

    @staticmethod
    def _tree_sort_key(code: str):
        return (code.lower(), code)

    def _tree_label(self, data_idx: int) -> str:
        return self.tree_model.tree_label(self.rows[data_idx])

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

            build = self.tree_model.build(
                lambda requirement: self._is_row_status_visible(requirement)
            )
            code_to_index = build.code_to_index
            children_map = build.children_map
            covered: set[str] = set()

            def add_node(parent_item, code: str, path: set[str]):
                # Guard against cycles in repositories edited outside this app.
                if code in path:
                    return
                data_idx = code_to_index[code]
                item = self.tree.AppendItem(parent_item, self._tree_label(data_idx))
                self.tree_item_to_data[item] = data_idx
                self.data_to_tree_items.setdefault(data_idx, []).append(item)

                status = self.rows[data_idx].status.strip()
                colour_spec = status_colour_spec(status)
                self.tree.SetItemTextColour(item, _as_wx_colour(colour_spec["tree"]))
                if status.lower() == "active":
                    self.tree.SetItemBold(item, True)

                for child_code in children_map.get(code, []):
                    add_node(item, child_code, path | {code})
                covered.add(code)

            for code in build.roots:
                add_node(root, code, set())
            # Anything left is part of a cycle or references only missing parents.
            for code in build.ordered_codes:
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
                    req_id = self.rows[data_idx].id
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
                        self.tree_view.reveal(item)
                        break
        finally:
            self._suppress_tree_event = previous_suppression

    def _reveal_tree_item(self, item):
        self.tree_view.reveal(item)

    def _select_tree_item(self, data_idx: int | None):
        if data_idx is None:
            return
        previous_suppression = self._suppress_tree_event
        self._suppress_tree_event = True
        try:
            self.tree_view.select_data_index(data_idx, self.data_to_tree_items)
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
        self.tree_view.expand_all()

    def on_collapse_tree(self, event):
        self.tree_view.collapse_all()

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
